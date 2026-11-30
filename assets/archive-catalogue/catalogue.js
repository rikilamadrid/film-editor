'use strict';
const archive = JSON.parse(document.getElementById('archive-data').textContent);
const films = archive.films;
const $ = id => document.getElementById(id);
const node = (tag, text, className) => { const el = document.createElement(tag); if (text !== undefined) el.textContent = text; if(className) el.className = className; return el; };
const minutes = seconds => seconds == null ? 'Duration unknown' : seconds < 3600 ? `${Math.floor(seconds/60)}:${String(Math.floor(seconds%60)).padStart(2,'0')}` : `${Math.floor(seconds/3600)}:${String(Math.floor(seconds/60)%60).padStart(2,'0')}:${String(Math.floor(seconds%60)).padStart(2,'0')}`;
const unique = key => [...new Set(films.flatMap(f=>Array.isArray(f[key])?f[key]:[f[key]]))].sort();
const complete = films.filter(f=>['approved','published'].includes(f.status)).length;
for (const [value,label] of [[films.length,'Original films'],[unique('year').filter(y=>y!=='Unknown year').length,'Years collected'],[Math.round(films.reduce((s,f)=>s+(f.duration||0),0)/60),'Minutes preserved'],[complete,'New editions approved']]) {const stat=node('div',undefined,'stat');stat.append(node('strong',value),node('span',label));$('stats').append(stat);}
$('count').textContent=films.length?String(films.length):'';
$('progress').textContent=films.length?`${complete} of ${films.length} originals have an approved or published edition`: 'Awaiting your first import';
$('archive-note').textContent=`${archive.archives} ZIPs recorded · ${archive.duplicates} duplicates · ${archive.unresolved} unresolved assets${archive.batch_notice?" · "+archive.batch_notice:""}`;
for (const [id,key] of [['year','year'],['category','categories'],['quality','quality'],['status','status']]) for(const value of unique(key)){const option=node('option',value);option.value=value;$(id).append(option);}
const collections=[];
for(const category of unique('categories')) collections.push({name:category,key:'category',value:category,count:films.filter(f=>f.categories.includes(category)).length});
if(!collections.length) for(const year of unique('year').filter(y=>y!=='Unknown year').reverse()) collections.push({name:year,key:'year',value:year,count:films.filter(f=>f.year===year).length});
for(const collection of collections.slice(0,8)){const button=node('button',collection.name,'collection');button.append(node('small',`${collection.count} film${collection.count===1?'':'s'}`));button.addEventListener('click',()=>{$(collection.key).value=collection.value;render();$('grid').scrollIntoView({behavior:'smooth',block:'start'});});$('collections').append(button);}
$('collections-section').hidden=!collections.length;
let recommendationCount=0;
for(const recommendation of archive.recommendations||[]){const film=films.find(f=>f.id===recommendation.film_id);if(!film)continue;const item=node('article',undefined,'recommendation');const button=node('button',`${++recommendationCount}. ${film.title}`);button.addEventListener('click',()=>detail(film));item.append(button,node('p',recommendation.reason),node('small',`Evidence: ${recommendation.evidence||'Not recorded'}`));$('recommendations').append(item);}
$('recommendations-section').hidden=recommendationCount===0;
function detail(f){
 const body=$('detail-body');body.replaceChildren();
 if(f.media){const video=node('video',undefined,'detail-video');video.controls=true;video.preload='metadata';video.src=f.media;if(f.thumb)video.poster=f.thumb;body.append(video);}
 else if(f.thumb){const img=node('img',undefined,'detail-poster');img.src=f.thumb;img.alt=f.title;body.append(img);}
 const text=node('div',undefined,'detail-text');text.append(node('div',`${f.year} / ${f.status.replaceAll('-',' ')}`,'eyebrow'),node('h2',f.title));text.querySelector('h2').id='detail-title';
 if(!f.media)text.append(node('p','Local preview unavailable. The media file is missing or outside this archive.','notice'));
 else text.append(node('p',f.preview_kind==='browser-proxy'?'Browser preview · reduced-resolution H.264 copy. Original preserved separately.':'Original local file. Playback depends on your browser’s codec support.','notice'));
 if(f.description)text.append(node('p',f.description));
 if(f.url){const link=node('a','Watch the original on YouTube ↗');link.href=f.url;link.target='_blank';link.rel='noopener noreferrer';text.append(link);}
 const dl=node('dl');for(const [key,value] of [['Date',f.published||'Unknown'],['Collection year',f.year==='Unknown year'?'Unknown':`${f.year} (${f.year_evidence})`],['Duration',minutes(f.duration)],['Picture',f.width&&f.height?`${f.width} × ${f.height} · ${f.quality}`:'Unknown'],['Video codec',f.video_codec],['Audio codec',f.audio_codec],['Collection',f.categories.join(', ')||'Uncategorised'],['Production',f.status],['Editions recorded',String(f.editions)],['Local original',f.local_path||'Unavailable'],['SHA-256',f.sha256||'Not recorded']])dl.append(node('dt',key),node('dd',value));text.append(dl);body.append(text);$('detail').showModal();
}
const dateKey=f=>f.published||(f.year==='Unknown year'?'':f.year);
function render(){
 const query=$('search').value.toLocaleLowerCase().trim();let selected=films.filter(f=>(!query||`${f.title} ${f.description} ${f.categories.join(' ')}`.toLocaleLowerCase().includes(query))&&(!$('year').value||f.year===$('year').value)&&(!$('category').value||f.categories.includes($('category').value))&&(!$('quality').value||f.quality===$('quality').value)&&(!$('status').value||f.status===$('status').value));
 const sort=$('sort').value;selected.sort((a,b)=>sort==='title'?a.title.localeCompare(b.title):sort==='longest'?(b.duration??-1)-(a.duration??-1):sort==='shortest'?(a.duration??Infinity)-(b.duration??Infinity):dateKey(a)&&dateKey(b)?(sort==='oldest'?dateKey(a).localeCompare(dateKey(b)):dateKey(b).localeCompare(dateKey(a))):dateKey(a)?-1:dateKey(b)?1:a.title.localeCompare(b.title));
 $('grid').replaceChildren();for(const f of selected){const card=node('button',undefined,'film');card.setAttribute('aria-label',`View ${f.title}`);const picture=node('div',undefined,'picture');if(f.thumb){const img=node('img');img.loading='lazy';img.src=f.thumb;img.alt='';picture.append(img);}else picture.append(node('span','◉','placeholder'));if(f.media){const play=node('div',undefined,'play');play.setAttribute('aria-hidden','true');play.append(node('span','▶'));picture.append(play);}picture.append(node('span',minutes(f.duration),'duration'));const meta=node('div',undefined,'film-meta');meta.append(node('span',f.year),node('span','·'),node('span',f.quality),node('span',f.status,'badge'));card.append(picture,node('h3',f.title),meta);card.addEventListener('click',()=>detail(f));$('grid').append(card);}
 $('empty').hidden=films.length!==0;$('no-results').hidden=selected.length!==0||films.length===0;$('count').textContent=films.length?`${selected.length} / ${films.length}`:'';
}
for(const id of ['search','sort','year','category','quality','status'])$(id).addEventListener(id==='search'?'input':'change',render);
$('reset').addEventListener('click',()=>{for(const id of ['search','year','category','quality','status'])$(id).value='';$('sort').value='newest';render();});
function stopPreview(){const video=$('detail').querySelector('video');if(video){video.pause();video.removeAttribute('src');video.load();}}
$('close-detail').addEventListener('click',()=>$('detail').close());$('detail').addEventListener('close',stopPreview);$('detail').addEventListener('click',e=>{if(e.target===$('detail')){const r=$('detail').getBoundingClientRect();if(e.clientX<r.left||e.clientX>r.right||e.clientY<r.top||e.clientY>r.bottom)$('detail').close();}});
render();
