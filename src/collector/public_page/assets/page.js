(function () {
  'use strict';
  var root = document.documentElement;
  var body = document.body;
  var $ = function (id) {
    return document.getElementById(id);
  };

  // --- language -----------------------------------------------------------
  function applyLang() {
    var lang = root.lang;
    document.title = body.dataset[lang === 'ru' ? 'titleRu' : 'titleEn'];
    var q = $('q');
    if (q) q.placeholder = q.dataset[lang];
  }
  $('lng').addEventListener('click', function () {
    root.lang = root.lang === 'ru' ? 'en' : 'ru';
    try {
      localStorage.setItem('lang', root.lang);
    } catch (e) {
      /* the choice lasts until the page is closed */
    }
    applyLang();
  });
  applyLang();

  var list = $('list');
  if (!list) return;

  // --- YouTube: one player at a time, nothing loads before a tap -------------
  function frame(video, start, title) {
    var f = document.createElement('iframe');
    f.allow = 'autoplay; encrypted-media; fullscreen; picture-in-picture';
    f.allowFullscreen = true;
    f.referrerPolicy = 'strict-origin-when-cross-origin'; // YouTube refuses to play without it
    f.title = title;
    f.src =
      'https://www.youtube-nocookie.com/embed/' + video + '?autoplay=1&playsinline=1&start=' + start;
    return f;
  }

  var cover = $('cover');
  var coverPlayer = null;
  function closeCover() {
    if (!coverPlayer) return;
    coverPlayer.replaceWith(cover);
    coverPlayer = null;
  }
  if (cover && cover.dataset.video)
    cover.addEventListener('click', function (e) {
      if (e.metaKey || e.ctrlKey) return; // "open in a new tab" keeps working
      e.preventDefault();
      closeTrack();
      coverPlayer = document.createElement('div');
      coverPlayer.className = 'cover';
      coverPlayer.append(frame(cover.dataset.video, 0, document.title));
      cover.replaceWith(coverPlayer);
    });

  var player = $('player');
  var playing = null; // video id
  function link(a, base, id) {
    a.hidden = !id;
    if (id) a.href = base + id;
  }
  function closeTrack() {
    playing = null;
    $('vid').replaceChildren();
    player.hidden = true;
    body.classList.remove('playing');
    mark();
  }
  function mark() {
    document.querySelectorAll('.tr').forEach(function (r) {
      r.classList.toggle('on', !!playing && r.dataset.video === playing);
    });
  }
  function play(row) {
    var d = row.dataset;
    closeCover();
    playing = d.video;
    $('vid').replaceChildren(frame(d.video, d.start, d.title));
    $('pt').textContent = d.title;
    $('pa').textContent = d.artists;
    link($('ps'), 'https://open.spotify.com/track/', d.spotify);
    link($('py'), 'https://music.youtube.com/watch?v=', d.video);
    player.hidden = false;
    body.classList.add('playing');
    mark();
    // Keep the tapped row between the sticky search field and the player.
    var r = row.getBoundingClientRect();
    var top = document.querySelector('.find').offsetHeight;
    if (r.top < top || r.bottom > innerHeight - player.offsetHeight)
      scrollBy({ top: r.top - top - 8 });
  }
  function onRow(e) {
    var go = e.target.closest('button.go');
    if (go) play(go.closest('.tr'));
  }
  list.addEventListener('click', onRow);
  $('px').addEventListener('click', closeTrack);
  addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && playing) closeTrack();
  });

  // --- tracklist and search ----------------------------------------------
  var all = $('all');
  if (all)
    all.addEventListener('click', function () {
      list.classList.remove('short');
      all.hidden = true;
    });

  var LETTERS = { ø: 'o', ł: 'l', đ: 'd', ß: 'ss', æ: 'ae' };
  function plain(s) {
    return s
      .toLowerCase()
      .normalize('NFD')
      .replace(/[\u0300-\u036f.'’`"]/g, '')
      .replace(/[øłđßæ]/g, function (c) {
        return LETTERS[c];
      });
  }

  var here = Number(body.dataset.episode);
  // Until the file with every episode arrives (or if it never does), search this one.
  var tracks = Array.prototype.map.call(list.children, function (li, i) {
    var d = li.dataset;
    return [d.title, d.artists, d.spotify, d.video, d.start, here, i + 1];
  });
  var loading = null;
  function loadAll() {
    if (loading) return;
    loading = fetch(body.dataset.tracks)
      .then(function (r) {
        if (!r.ok) throw new Error(r.status);
        return r.json();
      })
      .then(function (data) {
        tracks = data;
        search();
      })
      .catch(function () {
        loading = null; // the next focus or letter tries again
      });
  }

  function el(tag, cls, text) {
    var n = document.createElement(tag);
    if (cls) n.className = cls;
    if (text) n.textContent = text;
    return n;
  }
  function out(text, href) {
    var a = el('a', '', text);
    a.href = href;
    a.target = '_blank';
    a.rel = 'noopener';
    return a;
  }
  // The same markup as `_track_row` in render.py.
  function row(t) {
    var li = el('li', 'tr');
    var d = li.dataset;
    d.title = t[0];
    d.artists = t[1];
    if (t[2]) d.spotify = t[2];
    if (t[3]) d.video = t[3];
    d.start = t[4];
    var go = el(t[3] ? 'button' : 'div', 'go');
    go.append(el('span', 'no', String(t[6])));
    if (t[3]) {
      go.type = 'button';
      var pl = el('span', 'pl');
      pl.append($('play-icon').content.cloneNode(true));
      go.append(pl);
    }
    var tx = el('span', 'tx');
    tx.append(el('b', '', t[0]), el('small', '', t[1]));
    go.append(tx);
    li.append(go);
    if (t[5] !== here) {
      var em = el('em');
      var n = String(t[5]).padStart(2, '0');
      ['ru', 'en'].forEach(function (lang) {
        var s = el('span', '', (lang === 'ru' ? 'Выпуск ' : 'Episode ') + n);
        s.lang = lang;
        em.append(s);
      });
      li.append(em);
    }
    if (!t[3] && t[2]) {
      var ln = el('span', 'ln');
      ln.append(out('Spotify', 'https://open.spotify.com/track/' + t[2]));
      li.append(ln);
    }
    return li;
  }

  var q = $('q');
  var found = $('found');
  // "7", "#7", "№ 07": the tracks with that number, the open episode's first.
  function numbered(query) {
    var number = /^[#№]?\s*0*(\d+)$/.exec(query.trim());
    if (!number) return [];
    return tracks
      .filter(function (t) {
        return t[6] === Number(number[1]);
      })
      .sort(function (a, b) {
        return (b[5] === here) - (a[5] === here);
      });
  }
  function search() {
    var words = plain(q.value).split(/\s+/).filter(Boolean);
    var on = words.length > 0;
    var hits = numbered(q.value);
    if (on)
      hits = hits.concat(
        tracks.filter(function (t) {
          var text = plain(t[0] + ' ' + t[1]);
          return (
            !hits.includes(t) &&
            words.every(function (w) {
              return text.includes(w);
            })
          );
        }),
      );
    list.hidden = on;
    if (all) all.hidden = on || !list.classList.contains('short');
    found.hidden = !on;
    found.replaceChildren.apply(found, hits.map(row));
    $('none').hidden = !on || hits.length > 0;
    mark();
  }
  found.addEventListener('click', onRow);
  q.addEventListener('input', function () {
    loadAll();
    search();
  });
  q.addEventListener('focus', function () {
    loadAll();
    // On a phone the keyboard takes half the screen: put the field at the top.
    if (innerWidth < 760) document.querySelector('.find').scrollIntoView();
  });
  q.addEventListener('keydown', function (e) {
    if (e.key === 'Enter') q.blur(); // hides the phone keyboard
  });
})();
