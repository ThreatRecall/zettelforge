window.HeaderComponent = {
  init: function() {
    var header = document.getElementById('header-root');
    var sidebar = document.getElementById('sidebar-root');
    var toggle = document.createElement('button');
    toggle.className = 'btn sidebar-toggle';
    toggle.setAttribute('aria-controls', sidebar.id);
    header.append(toggle, window.UI.brand());

    function setOpen(open) {
      sidebar.classList.toggle('open', open);
      toggle.setAttribute('aria-expanded', String(open));
      toggle.setAttribute('aria-label', open ? 'Close navigation' : 'Open navigation');
      toggle.replaceChildren(window.UI.icon(open ? 'close' : 'menu'));
    }

    setOpen(false);
    toggle.addEventListener('click', function() {
      setOpen(!sidebar.classList.contains('open'));
    });
    document.addEventListener('keydown', function(event) {
      if (event.key === 'Escape' && sidebar.classList.contains('open')) {
        setOpen(false);
        toggle.focus();
      }
    });
    document.addEventListener('click', function(event) {
      // The icon is replaced during the click, so the target may be detached.
      if (!sidebar.classList.contains('open') || event.composedPath().includes(toggle)) return;
      if (sidebar.contains(event.target) && !event.target.closest('a')) return;
      if (sidebar.contains(event.target)) toggle.focus();
      setOpen(false);
    });
    window.matchMedia('(max-width: 768px)').addEventListener('change', function() { setOpen(false); });
    this.close = function() { setOpen(false); };
  }
};
