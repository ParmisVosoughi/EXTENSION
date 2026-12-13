/* v1.1 responsive tables: every <table> gets a scroll wrapper; on phones rows become labelled cards. Idempotent, runs after each render. */
(function(){let q=0;function rt(){q=0;document.querySelectorAll("#app table").forEach(t=>{
 if(!t.parentElement.classList.contains("tw")){const w=document.createElement("div");w.className="tw";t.parentElement.insertBefore(w,t);w.appendChild(t)}
 if(t.dataset.rc)return;const rows=[...t.rows];if(!rows.length)return;const hd=[...rows[0].cells].map(c=>c.textContent.trim());
 rows.forEach((r,i)=>{const hdr=[...r.cells].every(c=>c.tagName==="TH");if(hdr)r.classList.add("rh");else[...r.cells].forEach((c,j)=>{if(!c.dataset.l)c.dataset.l=hd[j]||""})});t.dataset.rc=1;t.classList.add("rc")})}
 const go=()=>{if(!q)q=requestAnimationFrame(rt)};new MutationObserver(go).observe(document.body,{childList:true,subtree:true});go()})();
