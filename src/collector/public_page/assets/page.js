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

  var player = $('player');
  var playing = null; // video id
  function link(a, base, id) {
    a.hidden = !id;
    if (id) a.href = base + id;
  }
  function closeTrack() {
    playing = null;
    asked++; // notes still on their way are not wanted any more
    more.hidden = true;
    openAbout(false);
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
  // *similar*: a track of the notes, which stay about the track they belong to.
  function play(row, similar) {
    var d = row.dataset;
    playing = d.video;
    $('vid').replaceChildren(frame(d.video, d.start, d.title));
    $('pt').textContent = d.title;
    $('pa').textContent = d.artists;
    link($('ps'), 'https://open.spotify.com/track/', d.spotify);
    link($('py'), 'https://music.youtube.com/watch?v=', d.video);
    player.hidden = false;
    body.classList.add('playing');
    mark();
    if (similar) return;
    keepInSight(row);
    showNotes(row);
  }
  // Between the sticky search field and the player.
  function keepInSight(row) {
    var r = row.getBoundingClientRect();
    var top = document.querySelector('.find').offsetHeight;
    if (r.top < top || r.bottom > innerHeight - player.offsetHeight)
      scrollBy({ top: r.top - top - 8 });
  }

  // --- about the track ------------------------------------------------------
  var more = $('more');
  var about = $('about');
  var asked = 0; // counts taps, so that a slow answer can't replace a newer one
  var files = {}; // episode number -> the address of its notes
  var loaded = {}; // episode number -> a promise of its notes
  var ready = {}; // episode number -> true when that promise can answer at once
  function openAbout(open) {
    about.hidden = !open;
    more.setAttribute('aria-expanded', String(open));
  }
  function notesOf(episode) {
    if (!files[episode]) return Promise.resolve([]);
    if (!loaded[episode])
      loaded[episode] = fetch(files[episode])
        .then(function (r) {
          if (!r.ok) throw new Error(r.status);
          return r.json();
        })
        .then(function (notes) {
          ready[episode] = true;
          return notes;
        })
        .catch(function () {
          delete loaded[episode]; // the next tap tries again
          return [];
        });
    return loaded[episode];
  }
  function two(ru, en) {
    var both = document.createDocumentFragment();
    [
      ['ru', ru],
      ['en', en],
    ].forEach(function (x) {
      var s = el('span', '', x[1]);
      s.lang = x[0];
      both.append(s);
    });
    return both;
  }
  function showNotes(tapped) {
    var d = tapped.dataset;
    var turn = ++asked;
    var at = scrollY;
    if (!ready[d.episode]) {
      // The notes on screen are about another track: they don't wait for the new ones.
      more.hidden = true;
      openAbout(false);
    }
    notesOf(d.episode).then(function (notes) {
      if (turn !== asked) return;
      var note = notes[d.number - 1];
      more.hidden = !note;
      if (!note) return openAbout(false);
      fill(note, d.title);
      // The button made the player taller. Somebody who scrolled on is not pulled back.
      if (tapped.isConnected && scrollY === at) keepInSight(tapped);
    });
  }
  function fill(note, title) {
    $('lines').replaceChildren.apply(
      $('lines'),
      note.lines.map(function (line) {
        var p = el('p');
        p.append(el('b', '', line[0]), ' · ', two(line[1], line[2]));
        return p;
      }),
    );
    $('alike').hidden = !note.similar.length;
    $('like').textContent = title;
    $('why').hidden = !note.compared;
    $('why').replaceChildren(
      two(
        'CLOUDER сравнил звук ' + note.compared.toLocaleString('ru') + ' DnB-треков',
        'CLOUDER compared the sound of ' + note.compared.toLocaleString('en') + ' DnB tracks',
      ),
    );
    $('similar').replaceChildren.apply(
      $('similar'),
      note.similar.map(function (t) {
        return row(t.concat(here));
      }),
    );
    about.scrollTop = 0;
    mark();
  }
  more.addEventListener('click', function () {
    openAbout(about.hidden);
  });
  $('similar').addEventListener('click', function (e) {
    var go = e.target.closest('button.go');
    if (go) play(go.closest('.tr'), true);
  });

  function onRow(e) {
    var go = e.target.closest('button.go');
    if (go) play(go.closest('.tr'));
  }
  list.addEventListener('click', onRow);
  $('px').addEventListener('click', closeTrack);
  addEventListener('keydown', function (e) {
    if (e.key !== 'Escape' || !playing) return;
    if (about.hidden) closeTrack();
    else openAbout(false);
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
  files[here] = body.dataset.notes;
  // Until the file with every episode arrives (or if it never does), search this one.
  var tracks = Array.prototype.map.call(list.children, function (li, i) {
    var d = li.dataset;
    d.episode = here;
    d.number = i + 1;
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
        tracks = data.tracks;
        files = data.notes;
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
  // The same markup as `_track_row` in render.py. A similar track has no number.
  function row(t) {
    var li = el('li', 'tr');
    var d = li.dataset;
    d.title = t[0];
    d.artists = t[1];
    if (t[2]) d.spotify = t[2];
    if (t[3]) d.video = t[3];
    d.start = t[4];
    var go = el(t[3] ? 'button' : 'div', 'go');
    if (t[6]) {
      d.episode = t[5];
      d.number = t[6];
      go.append(el('span', 'no', String(t[6])));
    }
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
      em.append(two('Выпуск ' + n, 'Episode ' + n));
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
