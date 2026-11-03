"""Strict, round-trippable Markdown profiles: # A / description / ## 1 / question."""
import hashlib
import re


def revision(text):
    return hashlib.sha256(text.encode('utf-8')).hexdigest()


def parse_profile(text):
    if not isinstance(text, str) or len(text) > 100000:
        raise ValueError('Profile must be text, at most 100,000 characters.')
    domains = []
    target = None
    for lineno, line in enumerate(text.splitlines(), 1):
        area = re.fullmatch(r'# ([A-Z])\s*', line)
        question = re.fullmatch(r'## ([1-9][0-9]*)\s*', line)
        if area:
            if area[1] != chr(65 + len(domains)):
                raise ValueError(f'Line {lineno}: areas must be ordered A, B, C…')
            domains.append(dict(id=area[1], description='', questions=[]))
            target = (domains[-1], 'description')
        elif question:
            if not domains or int(question[1]) != len(domains[-1]['questions']) + 1:
                raise ValueError(f'Line {lineno}: questions must start at 1 in each area and be consecutive.')
            q = dict(id=f"{domains[-1]['id']}{question[1]}", text='')
            domains[-1]['questions'].append(q)
            target = (q, 'text')
        elif re.match(r'^\s*#', line):
            raise ValueError(f'Line {lineno}: use only # A for an area or ## 1 for a question.')
        elif target is None:
            if line.strip():
                raise ValueError(f'Line {lineno}: start with # A.')
        else:
            obj, key = target
            obj[key] += line + '\n'
    if not domains:
        raise ValueError('Add at least one research area.')
    for domain in domains:
        domain['description'] = domain['description'].strip()
        if not domain['description'] or not domain['questions']:
            raise ValueError(f"Area {domain['id']} needs a description and at least one question.")
        for q in domain['questions']:
            q['text'] = q['text'].strip()
            if not q['text']:
                raise ValueError(f"Question {q['id']} is empty.")
    return domains


def format_profile(domains):
    if not isinstance(domains, list) or not 1 <= len(domains) <= 26:
        raise ValueError('Use between 1 and 26 research areas.')
    lines = []
    for i, domain in enumerate(domains):
        if not isinstance(domain, dict) or not isinstance(domain.get('description'), str):
            raise ValueError('Each area needs a description.')
        questions = domain.get('questions')
        if not isinstance(questions, list) or not questions:
            raise ValueError('Each area needs at least one question.')
        lines += [f'# {chr(65+i)}', domain['description'].strip(), '']
        for j, question in enumerate(questions, 1):
            if not isinstance(question, str):
                raise ValueError('Questions must be text.')
            lines += [f'## {j}', question.strip(), '']
    text = '\n'.join(lines).rstrip() + '\n'
    parsed = parse_profile(text)
    # Reject pasted structural headings inside fields, even if they form valid Markdown.
    if len(parsed) != len(domains) or any(len(p['questions']) != len(d['questions']) for p,d in zip(parsed,domains)):
        raise ValueError('Do not put area or question headings inside text fields.')
    return text
