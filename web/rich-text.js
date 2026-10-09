// Parse math before Markdown can consume backslashes or interpret underscores.
// Code spans/blocks stay literal. Render locally, then sanitize the complete HTML.
const mathPatterns = [
 {pattern:/^\$\$([\s\S]+?)\$\$/,display:true},
 {pattern:/^\\\[([\s\S]+?)\\\]/,display:true},
 {pattern:/^\\\(([\s\S]+?)\\\)/,display:false},
 {pattern:/^\$((?:\\.|[^$\n\\])+)\$(?!\$)/,display:false},
];
function mathToken(src){
 for(const {pattern,display} of mathPatterns){
  const match=src.match(pattern);
  if(match)return {type:'paperMath',raw:match[0],text:match[1],display};
 }
}
marked.use({extensions:[{
 name:'paperMath',level:'inline',
 start(src){const i=src.search(/\$|\\[\[(]/);return i<0?undefined:i;},
 tokenizer:mathToken,
 renderer(token){return katex.renderToString(token.text,{displayMode:token.display,throwOnError:false,trust:false,strict:'ignore',maxExpand:1000});}
}],renderer:{html({text}){return text.replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;');}}});
function richText(text,inline=false,inButton=false){
 const parsed=(inline?marked.parseInline:marked.parse)(String(text??''),{breaks:false});
 return DOMPurify.sanitize(parsed,{
  FORBID_TAGS:inButton?['a','img','style','input','button']:['img','style','input','button'],
  FORBID_ATTR:['id','name'],
 });
}
