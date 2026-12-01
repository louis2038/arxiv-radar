"""Migrate an offline copy of a legacy database to a distinct, empty server database."""

import argparse
from collections import defaultdict
from collections.abc import Mapping
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import sys
from typing import Any

from domain_scoring import metric
from research_profiles import parse_profile
from server_store import ServerStore


def _rows(connection, table):
    if table not in {'profiles', 'project_versions', 'paper_lists', 'paper_list_items', 'articles', 'evaluations', 'model_requests'}:
        raise ValueError('Unknown legacy table.')
    if connection.execute('SELECT 1 FROM sqlite_master WHERE type = ? AND name = ?', ('table', table)).fetchone():
        return connection.execute(f'SELECT * FROM {table}')
    return ()


def _ownership(ownership, profiles, lists, accounts):
    if not isinstance(ownership, Mapping) or set(ownership) - {'profiles', 'lists'}:
        raise ValueError('Expected an ownership object with profiles and lists.')
    groups = []
    for key, allowed in (('profiles', profiles), ('lists', lists)):
        group = ownership.get(key, {})
        if not isinstance(group, Mapping):
            raise ValueError(f'Expected an object for {key}.')
        if set(group) - allowed.keys():
            raise ValueError(f'Unknown legacy object in {key}.')
        if any(not isinstance(user, str) or user not in accounts for user in group.values()):
            raise ValueError(f'Unknown destination account in {key}.')
        groups.append({name: accounts[username] for name, username in group.items()})
    return groups


def _migrate(connection, source, ownership):
    accounts = dict(connection.execute('SELECT username,id FROM accounts'))
    profiles = {row['name']: row['current_version'] for row in _rows(source, 'profiles')}
    versions = {row['version']: dict(row) for row in _rows(source, 'project_versions')}
    lists = {str(row['id']): row['name'] for row in _rows(source, 'paper_lists')}
    profile_owner, list_owner = _ownership(ownership, profiles, lists, accounts)
    report = dict(articles=0, axes=0, lists=0, imported_scores=0, skipped_aggregate_scores=0,
                  skipped_unmatched_domains=0, unassigned_profiles=sorted(profiles.keys() - profile_owner.keys()),
                  unassigned_lists=sorted(lists.keys() - list_owner.keys()), invalid_profiles=[])
    for row in _rows(source, 'articles'):
        core = [row[key] for key in ('arxiv_id', 'publication_date', 'authors', 'title', 'abstract', 'categories')]
        optional = [dict(row).get(key) for key in ('scites', 'scites_fetched_at')]
        connection.execute('''INSERT INTO articles(arxiv_id, publication_date, authors, title, abstract,
            categories, scites, scites_fetched_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)''', (*core, *optional))
        report['articles'] += 1
    targets = defaultdict(list)
    for profile, owner in sorted(profile_owner.items()):
        try:
            domains = parse_profile(versions[profiles[profile]]['description'])
        except (ValueError, KeyError):
            report['invalid_profiles'].append(profile)
            continue
        for domain in domains:
            name = f"{profile}-{domain['id']}"
            context = domain['description'].strip()
            questions = tuple(q['text'].strip() for q in domain['questions'])
            axis = connection.execute('INSERT INTO axes(owner_id,name,name_key) VALUES (?,?,?)',
                                      (owner, name, name.casefold())).lastrowid
            vid = connection.execute('''INSERT INTO axis_versions(axis_id,version_number,context,questions) VALUES (?,1,?,?)''',
                                     (axis, context, json.dumps(questions))).lastrowid
            targets[(profile, context, questions)].append(vid)
            report['axes'] += 1
    new_lists = {}
    for old_id, owner in sorted(list_owner.items()):
        name = lists[old_id]
        new_lists[old_id] = connection.execute('INSERT INTO account_lists(owner_id,name,name_key) VALUES (?,?,?)',
                                               (owner, name, name.casefold())).lastrowid
    for row in _rows(source, 'paper_list_items'):
        if list_id := new_lists.get(str(row['list_id'])):
            connection.execute('INSERT INTO account_list_items VALUES (?,?)', (list_id, row['arxiv_id']))
    report['lists'] = len(new_lists)

    requests = {row['id']: row for row in _rows(source, 'model_requests')}
    migrated_requests = {}
    matches = {}
    for row in _rows(source, 'evaluations'):
        old = dict(row)
        profile = versions.get(old['project_version'], {}).get('profile_name')
        if profile not in profile_owner:
            continue
        if not old.get('domains'):
            report['skipped_aggregate_scores'] += 1
            continue
        for domain in json.loads(old['domains']):
            try:
                key = (profile, domain['description'].strip(), tuple(q['text'].strip() for q in domain['questions']))
                vid, = targets.get(key, ())
                score = {k: domain[k] for k in ('raw_score', 'confidence', 'context', 'probabilities')}
                metric(score['probabilities'])
                if any(type(score[k]) not in (int, float) or not 0 <= score[k] <= ceiling
                       for k, ceiling in (('raw_score', 3), ('confidence', 1), ('context', 1))):
                    raise ValueError('Invalid score metadata.')
            except (ValueError, KeyError, TypeError, AttributeError):
                report['skipped_unmatched_domains'] += 1
                continue
            pair = old['arxiv_id'], vid
            record = matches.get(pair)
            if record is None or old['evaluated_at'] > record[0]:
                matches[pair] = old['evaluated_at'], score, old.get('request_id')
    for (uid, vid), (stamp, score, old_request_id) in matches.items():
        if old_request_id in requests and old_request_id not in migrated_requests:
            request = requests[old_request_id]
            migrated_requests[old_request_id] = connection.execute('''INSERT INTO axis_model_requests(arxiv_id,model,input_tokens)
                VALUES (?,?,?)''', (request['arxiv_id'], request['model'], request['input_tokens'])).lastrowid
        connection.execute('''INSERT INTO axis_results(arxiv_id,axis_version_id,definition,request_id,evaluated_at)
            VALUES (?,?,?,?,?)''', (uid, vid, json.dumps(score), migrated_requests.get(old_request_id), stamp))
    report['imported_scores'] = len(matches)
    return report


def migrate_legacy(source: Path, dest: Path, ownership: Mapping[str, Mapping[str, str]]) -> dict[str, Any]:
    source, dest = source.resolve(strict=True), dest.resolve(strict=True)
    if source.samefile(dest):
        raise ValueError('Source and destination must be different SQLite databases.')
    with closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as original, ServerStore(dest) as store:
        original.row_factory = sqlite3.Row
        original.execute('BEGIN')
        if not original.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='articles'").fetchone():
            raise ValueError('Source does not contain a legacy catalogue.')
        with store.connection:
            store.connection.execute('BEGIN IMMEDIATE')
            occupied = store.connection.execute('''SELECT 1 FROM articles UNION ALL SELECT 1 FROM axes
                UNION ALL SELECT 1 FROM account_lists UNION ALL SELECT 1 FROM account_settings LIMIT 1''').fetchone()
            if occupied:
                raise ValueError('Migration requires an empty destination apart from its precreated accounts.')
            return _migrate(store.connection, original, ownership)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ('source', 'dest', 'mapping'):
        parser.add_argument(f'--{name}', required=True, type=Path)
    args = parser.parse_args()
    try:
        report = migrate_legacy(args.source, args.dest, json.loads(args.mapping.read_text(encoding='utf-8')))
    except (OSError, ValueError, sqlite3.Error) as exc:
        print(f'Migration refused: {exc}', file=sys.stderr)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == '__main__':
    sys.exit(main())
