// The recorder of the cross-site rollup (rollup_cross.html, and rollup_frame.html in the frame of another site): the same events with the
// same fields as the inline script of rollup.html (rollup_record.TYPES and rollup_record.FIELDS), recorded in the capture phase after the
// page's own handlers (there are none). The state has no select to read when the page has no element with the id `s`.
window.__events = [];
(function () {
  const name = n => n === window ? 'window' : n === document ? 'document' : n && n.nodeType === 1 ? (n.id || n.nodeName.toLowerCase()) : null;
  const num = (e, field) => (field in e && typeof e[field] === 'number') ? e[field] : null;
  const types = ["pointerdown", "mousedown", "pointerup", "mouseup", "click", "dblclick", "auxclick", "contextmenu", "focus", "blur",
                 "change", "input", "wheel", "scroll"];
  for (const type of types) {
    window.addEventListener(type, e => {
      window.__events.push({
        type: e.type, t: performance.now(), trusted: e.isTrusted, at: name(e.target), button: num(e, 'button'), buttons: num(e, 'buttons'),
        detail: num(e, 'detail'), cx: num(e, 'clientX'), cy: num(e, 'clientY'), sx: num(e, 'screenX'), sy: num(e, 'screenY'),
      });
    }, true);
  }
  window.__rollupReset = () => { window.__events.length = 0; };
  window.__rollupState = () => {
    const s = document.getElementById('s');
    return {scrollY: window.scrollY, selectedIndex: s ? s.selectedIndex : null, value: s ? s.value : null,
            active: name(document.activeElement), now: performance.now()};
  };
})();
