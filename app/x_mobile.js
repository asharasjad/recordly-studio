// Reflow the live public embed. Keep X's text, badges, links, emojis and media.
async () => {
  const article = document.querySelector("article");
  const avatar = article?.querySelector('[data-testid^="UserAvatar-Container"]');
  const time = article?.querySelector("time");
  const text = article?.querySelector('[data-testid="tweetText"]');
  if (!avatar || !time) return false;
  const rootBlock = node => {
    while (node && node.parentElement !== article) node = node.parentElement;
    return node;
  };
  const author = rootBlock(avatar), stamp = rootBlock(time);
  if (!author || !stamp || author === stamp) return false;
  const links = [...article.querySelectorAll('a')];
  const likes = links.find(a=>a.ariaLabel?.startsWith("Like."))?.innerText.trim();
  const replies = article.innerText.match(/Read ([\d,.]+[KM]?) repl/i)?.[1];
  const make = (tag, cls, content) => {
    const el=document.createElement(tag);
    el.className=cls;
    if(content) el.textContent=content;
    return el;
  };
  const paths = {
    back:"M20 12H4 M11 5l-7 7 7 7",
    reply:"M12 3C6 3 2.5 6.6 2.5 11.6c0 3.6 2.5 6.9 6.4 7.8V22c5.6-1.5 12.6-5.3 12.6-11C21.5 6.4 17.4 3 12 3Z",
    repost:"M2 8l4-4 4 4 M6 4v12a3 3 0 0 0 3 3h4 M22 16l-4 4-4-4 M18 20V8a3 3 0 0 0-3-3h-4",
    like:"M12 21C10 19.5 2 14.5 2 8.7A5.4 5.4 0 0 1 12 5.8a5.4 5.4 0 0 1 10 2.9C22 14.5 14 19.5 12 21Z",
    bookmark:"M5 21V4a1 1 0 0 1 1-1h12a1 1 0 0 1 1 1v17l-7-5Z",
    share:"M12 15V2m-5 5 5-5 5 5 M4 13v6a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-6"
  };
  const icon = name => {
    const svg = document.createElementNS("http://www.w3.org/2000/svg","svg");
    svg.setAttribute("viewBox","0 0 24 24");
    svg.innerHTML='<path d="'+paths[name]+'" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round" stroke-linecap="round"/>';
    return svg;
  };
  const css = document.createElement("style");
  css.textContent=`
    html,body {background:#000!important; margin:0!important; padding:0!important; overflow:hidden!important; width:100%!important; height:100%!important}
    #mobile {position:fixed; inset:0; box-sizing:border-box; background:#000; color:#f2f2f2; z-index:2147483647; font:16px Arial, sans-serif; text-align:left; -webkit-text-size-adjust:100%}
    #mobile * {font-family:Arial, sans-serif!important; box-sizing:border-box}
    #mobile .top {display:flex; flex-direction:row; align-items:center; justify-content:space-between; padding:0 17px; height:49px; font-size:18px; font-weight:700; border-bottom:1px solid #222528}
    #mobile .top svg {width:25px; height:25px}
    #mobile .dots {letter-spacing:1px;font-size:16px;line-height:1}
    #mobile .main {margin:0 16px;display:flex;flex-direction:column}
    #mobile .main > * {flex-shrink:0}
    #mobile .who {position:relative; padding:0!important;margin:10px 0 0!important}
    #mobile .who * {font-size:16px!important;line-height:20px!important}
    #mobile .who a {color:#f3f3f3}
    #mobile .who [data-testid*="verified"], #mobile .who svg[aria-label*="Verified"] {color:#1d9bf0!important; fill:#1d9bf0!important}
    #mobile .follow {position:absolute; right:0;top:50%;transform:translateY(-50%);color:#080808;background:#eff3f4;font-weight:700;border-radius:22px;padding:7px 19px;font-size:15px!important}
    #mobile .body, #mobile .body * {font-size:var(--size,21px)!important;line-height:1.24!important; letter-spacing:-.25px}
    #mobile .body {color:#f0f1f2!important;white-space:pre-wrap}
    #mobile .main a[aria-label="Watch on X"] {display:none!important}
    #mobile .stamp {font-size:15px;color:#8b98a5; padding:15px 0;border-bottom:1px solid #2f3336}
    #mobile .actions {height:53px;display:flex;flex-direction:row;justify-content:space-between;align-items:center;color:#909ba5;border-bottom:1px solid #2f3336;padding:0 5px}
    #mobile .action {display:flex;flex-direction:row;align-items:center; gap:6px;font-size:14px}
    #mobile .action svg {width:22px;height:22px}
    #mobile .sort {font-size:15px;font-weight:700;display:flex;flex-direction:row;align-items:center;gap:8px;padding:16px 0;color:#e7e9ea}
    #mobile .sort:after {content:"";width:6px;height:6px;border-bottom:1.7px solid currentColor;border-right:1.7px solid currentColor;transform:rotate(45deg) translateY(-2px)}
    #mobile .bottom {position:absolute;left:0;right:0;bottom:0;padding:10px 16px 26px;border-top:1px solid #242729;background:black}
    #mobile .field {background:#191b1e;color:#9098a0;border-radius:24px;padding:11px 18px;font-size:16px}
  `;
  document.head.append(css);
  const screen=make("section","");screen.id="mobile";
  const top=make("div","top"),main=make("div","main"),actions=make("div","actions");
  top.append(icon("back"),make("span","","Post"),make("span","dots","•••"));
  screen.append(top,main);
  const user=author.cloneNode(true);
  user.classList.add("who");
  for(const a of user.querySelectorAll("a")) if(a.ariaLabel==="View on X"||a.textContent.trim()==="Follow")a.remove();
  for(const s of user.querySelectorAll("span")) if(s.textContent.trim()==="·")s.remove();
  user.append(make("div","follow","Follow"));
  main.append(user);
  const content=[];
  for(let block=author.nextElementSibling; block&&block!==stamp; block=block.nextElementSibling) {
    const clone=block.cloneNode(true);
    if(text&&block.contains(text)) (clone.matches('[data-testid="tweetText"]')?clone:clone.querySelector('[data-testid="tweetText"]')).classList.add("body");
    clone.style.setProperty("margin-top","12px","important");
    content.push(clone);
    main.append(clone);
  }
  if(!content.length)return false;
  const created = new Date(time.getAttribute("datetime") || "");
  const format = opts => new Intl.DateTimeFormat("en-US",{timeZone:"Europe/London",...opts}).format(created);
  const when = Number.isNaN(created.getTime()) ? time.innerText :
    format({hour:"numeric",minute:"2-digit"})+" · "+format({month:"short",day:"numeric",year:"numeric"});
  main.append(make("div","stamp",when));
  for(const [name,n] of [["reply",replies],["repost"],["like",likes],["bookmark"],["share"]]){
    const action=make("div","action");
    action.append(icon(name));
    if(n && /^[0-9.,]+[KM]?$/i.test(n))action.append(make("span","",n));
    actions.append(action);
  }
  const sort=make("div","sort","Most relevant");
  main.append(actions,sort);
  const bottom=make("div","bottom");bottom.append(make("div","field","Post your reply"));
  document.body.append(screen);
  await document.fonts.ready;
  await Promise.race([Promise.all([...main.querySelectorAll("img")].map(i=>i.decode().catch(()=>{}))),new Promise(resolve=>setTimeout(resolve,3500))]);
  const height=window.innerHeight;
  for(let size=21;size>=17 && actions.getBoundingClientRect().bottom>height-3;size--){
    main.style.setProperty("--size",size+"px");
  }
  if (sort.getBoundingClientRect().bottom+12>height) sort.remove();
  screen.append(bottom);
  if (main.getBoundingClientRect().bottom+bottom.offsetHeight+8>height)bottom.remove();
  if (actions.getBoundingClientRect().bottom>height) {
    // Fit moderately long posts without cutting the text or engagement row.
    const ratio=(height-4)/actions.getBoundingClientRect().bottom;
    if(ratio<0.85) return false;
    screen.style.zoom=String(ratio);
  }
  // Fail closed if the embed changes or the mobile view is obscured.
  await new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve)));
  const visible = el => {
    const r=el.getBoundingClientRect();
    return r.width>0 && r.height>0 && r.left>=-1 && r.top>=-1 &&
      r.right<=innerWidth+1 && r.bottom<=innerHeight+1 &&
      el.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));
  };
  if (innerWidth!==440 || height!==894 || devicePixelRatio!==3 ||
      getComputedStyle(screen).backgroundColor!=="rgb(0, 0, 0)" ||
      ![top,user,actions].every(visible) || actions.children.length!==5 ||
      (bottom.isConnected && bottom.getBoundingClientRect().top<actions.getBoundingClientRect().bottom))
    return false;
  const body=main.querySelector(".body");
  if (text && (!body || !visible(body) || body.textContent!==text.textContent)) return false;
  if (!body?.innerText.trim() && !content.some(c=>c.querySelector("img,video"))) return false;
  if ([...main.querySelectorAll("img")].some(i=>i.offsetWidth>20 && (!i.complete || !i.naturalWidth))) return false;
  return ![...main.querySelectorAll("a,button")].some(el=>
    el.offsetWidth && /^(Copy link to post|Watch on X|Read [\d,.]+[KM]? replies)$/i.test(el.innerText.trim()));
}
