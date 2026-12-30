// Runs in <head>, before anything is drawn, so the page never flashes in the other language.
(function () {
  var saved = null;
  try {
    saved = localStorage.getItem('lang');
  } catch (e) {
    /* built-in browsers of Instagram and TikTok may block storage */
  }
  var preferred = (navigator.languages && navigator.languages[0]) || navigator.language || '';
  document.documentElement.lang =
    saved === 'ru' || saved === 'en' ? saved : /^ru\b/i.test(preferred) ? 'ru' : 'en';
  document.documentElement.classList.add('js');
})();
