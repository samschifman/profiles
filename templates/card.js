// Inlined at the end of each profile page. The page is complete without it;
// this only adds the share sheet and notes how the visitor arrived.
(function () {
  var doc = document;
  var src = new URLSearchParams(location.search).get('src');
  if (src === 'nfc' || src === 'qr') doc.documentElement.setAttribute('data-src', src);

  var sheet = doc.getElementById('share');
  var open = doc.getElementById('share-open');
  if (!sheet || !open || !sheet.showModal) return;

  var url = sheet.getAttribute('data-url');
  open.hidden = false;
  open.addEventListener('click', function () { sheet.showModal(); });
  doc.getElementById('share-close').addEventListener('click', function () { sheet.close(); });
  // A click on the dimmed area outside the sheet closes it.
  sheet.addEventListener('click', function (e) { if (e.target === sheet) sheet.close(); });

  var share = doc.getElementById('share-link');
  if (navigator.share) {
    share.addEventListener('click', function () {
      navigator.share({ title: doc.title, url: url }).catch(function () {});
    });
  } else {
    share.hidden = true;
  }

  var copy = doc.getElementById('copy-link');
  if (navigator.clipboard && navigator.clipboard.writeText) {
    var label = copy.querySelector('span');
    copy.addEventListener('click', function () {
      navigator.clipboard.writeText(url).then(function () {
        label.textContent = 'Copied';
        setTimeout(function () { label.textContent = 'Copy Link'; }, 1800);
      });
    });
  } else {
    copy.hidden = true;
  }
})();
