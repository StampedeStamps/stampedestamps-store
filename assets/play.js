/* Today's stamp, the stampede and the Play page (2026-12-29). Plain JavaScript, no outside code. It reads two files our
   own build writes each morning (assets/play.json, assets/years.json). It sends nothing and saves nothing in the browser,
   as privacy.html promises. */
(function () {
  'use strict';
  var calm = window.matchMedia && matchMedia('(prefers-reduced-motion: reduce)').matches;
  var MONTHS = ['January', 'February', 'March', 'April', 'May', 'June', 'July', 'August', 'September', 'October', 'November', 'December'];
  var files = {};
  function load(name) {
    if (!files[name]) files[name] = fetch('/assets/' + name).then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .catch(function (e) { delete files[name]; throw e; });
    return files[name];
  }
  function el(tag, cls, text) { var e = document.createElement(tag); if (cls) e.className = cls; if (text != null) e.textContent = text; return e; }
  function link(href, text) { var a = el('a', '', text); a.href = href; return a; }
  function page(item) { return '/catalog/item/' + item + '.html'; }
  function hash(s) { var h = 2166136261; for (var i = 0; i < s.length; i++) { h ^= s.charCodeAt(i); h = Math.imul(h, 16777619); } h ^= h >>> 15; h = Math.imul(h, 2246822519); h ^= h >>> 13; return h >>> 0; }
  function postmark(big, small) {
    var d = el('div');
    d.innerHTML = '<svg class="pm" viewBox="0 0 210 110" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="3">' +
      '<circle cx="55" cy="55" r="50"/><circle cx="55" cy="55" r="33" stroke-width="1.5"/><path d="M108 28q12-9 24 0t24 0 24 0 24 0M110 46q12-9 24 0t24 0 24 0 22 0M110 64q12-9 24 0t24 0 24 0 22 0M108 82q12-9 24 0t24 0 24 0 24 0"/>' +
      '<g fill="currentColor" stroke="none" text-anchor="middle" font-family="Arial,sans-serif" font-weight="700"><text x="55" y="53" font-size="17" class="a"></text><text x="55" y="69" font-size="12" class="b"></text>' +
      '<text x="55" y="18.500" font-size="10">STAMPEDE</text><text x="55" y="100" font-size="10">USA</text></g></svg>';
    d.querySelector('.a').textContent = big; d.querySelector('.b').textContent = small || '';
    return d.firstChild;
  }

  /* ---- the stampede ---- */
  var pull = document.querySelector('.pull');
  var herd = document.querySelector('.stampede');
  if (herd) {
    var run = herd.querySelector('.run'), whoa = el('button', 'whoa'), going = false;
    whoa.type = 'button';
    var gallop = function (go) {
      if (go && !herd.classList.contains('live')) {
        var twin = run.firstElementChild.cloneNode(true);      // a second copy follows the first, so the line never ends
        twin.setAttribute('aria-hidden', 'true');
        twin.querySelectorAll('a').forEach(function (a) { a.tabIndex = -1; });
        twin.querySelectorAll('img').forEach(function (i) { i.alt = ''; });
        run.appendChild(twin);
        herd.scrollLeft = 0;
        herd.style.setProperty('--t', run.firstElementChild.children.length * 5 + 's');
        herd.classList.add('live');
      }
      herd.classList.toggle('halt', !go);
      going = go;
      whoa.textContent = go ? 'Whoa! Stop the stampede' : 'Giddyup! Start the stampede';
    };
    // a visitor whose computer asks for less motion sees them standing still, and may set them running with the button
    whoa.addEventListener('click', function () {
      if (calm) { calm = false; herd.classList.add('asked'); if (pull) pull.classList.add('asked'); }
      gallop(!going);
    });
    gallop(!calm);
    herd.after(whoa);
    // a stamp reached by keyboard is brought fully onto the screen; the line goes back to its start when focus leaves it
    herd.addEventListener('focusin', function (e) {
      if (e.target.matches(':focus-visible')) e.target.scrollIntoView({ block: 'center', inline: 'center', behavior: 'instant' });
    });
    herd.addEventListener('focusout', function (e) {
      if (herd.classList.contains('live') && !herd.contains(e.relatedTarget)) herd.scrollLeft = 0;
    });
    if (window.IntersectionObserver) new IntersectionObserver(function (e) {
      herd.classList.toggle('away', !e[e.length - 1].isIntersecting);      // rest off screen, but stay reachable by Tab
    }, { rootMargin: '200px' }).observe(herd);
  }

  /* ---- today's stamp: "Pull another" ---- */
  if (pull) {
    var again = pull.querySelector('.again'), last = [pull.dataset.item], busy = false;
    again.hidden = false;
    again.addEventListener('click', function () {
      if (busy) return;
      busy = true;
      load('play.json').then(function (d) {
        var pool = d.pool.filter(function (p) { return last.indexOf(p.i) < 0; });
        if (!pool.length) { last = []; pool = d.pool; }
        var p = pool[Math.floor(Math.random() * pool.length)], img = new Image();
        last.push(p.i);
        function show() {
          function swap() {
            var old = pull.querySelector('.st img');
            img.alt = p.t; old.replaceWith(img);
            pull.querySelector('.mount a').href = pull.querySelector('.see').href = page(p.i);
            pull.querySelector('h3').textContent = p.h;
            pull.querySelector('.what').textContent = p.t;
            pull.querySelector('.tale').textContent = p.s;
            pull.classList.remove('landed'); void pull.offsetWidth; pull.classList.add('landed');
            busy = false;
          }
          if (calm) return swap();
          pull.classList.remove('landed'); pull.classList.add('turning');
          setTimeout(swap, 250);
          setTimeout(function () { pull.classList.remove('turning'); }, 510);
        }
        img.onload = show; img.onerror = function () { busy = false; }; img.src = '/' + p.p;
      }).catch(function () { busy = false; location.href = '/catalog/'; });
    });
  }

  /* ---- the Daily Five: guess the year ---- */
  var quiz = document.getElementById('quiz');
  if (quiz) load('play.json').then(function (d) {
    var now = new Date(), day = now.getFullYear() + '-' + (now.getMonth() + 1) + '-' + now.getDate();
    var pool = d.pool.filter(function (p) { return p.y; }), extra = 0, five, at, marks;
    function deal() {
      var salt = day + '/' + extra, seen = {};
      five = pool.slice().sort(function (a, b) { return hash(salt + a.i) - hash(salt + b.i); })
        .filter(function (p) { if (seen[p.y]) return false; return (seen[p.y] = true); }).slice(0, 5);
      at = 0; marks = [];
    }
    function choices(p) {
      var out = [p.y], n = 0, top = now.getFullYear();
      while (out.length < 4) {
        var h = hash(p.i + '#' + n++), y = p.y + (h % 2 ? 1 : -1) * (4 + (h >>> 3) % 24);
        if (y >= 1847 && y <= top && out.every(function (o) { return Math.abs(o - y) > 2; })) out.push(y);
      }
      return out.sort(function (a, b) { return a - b; });
    }
    function step() {
      var s = el('p', 'step');
      five.forEach(function (_, i) { s.appendChild(el('i', marks[i] == null ? '' : marks[i] ? 'y' : 'n')); });
      s.appendChild(el('span', '', 'Stamp ' + (at + 1) + ' of 5'));
      return s;
    }
    function ask(focus) {
      var p = five[at], mount = el('div', 'mount'), st = el('div', 'st'), img = new Image(), side = el('div'), clue = el('h3', '', p.h), box = el('div', 'years');
      quiz.classList.remove('landed'); quiz.textContent = '';
      img.src = '/' + p.p; img.alt = 'Mystery stamp ' + (at + 1) + ' of 5';
      st.appendChild(img); mount.appendChild(st);
      side.appendChild(step()); clue.tabIndex = -1; side.appendChild(clue);
      side.appendChild(el('p', '', 'That headline is your clue. What year is it from?'));
      choices(p).forEach(function (y) {
        var b = el('button', '', y); b.type = 'button';
        b.addEventListener('click', function () { answer(p, y, box, side, mount); });
        box.appendChild(b);
      });
      side.appendChild(box); quiz.appendChild(mount); quiz.appendChild(side);
      if (focus) clue.focus({ preventScroll: true });
    }
    function answer(p, y, box, side, mount) {
      var good = y === p.y; marks[at] = good;
      box.querySelectorAll('button').forEach(function (b) {
        b.disabled = true;
        if (+b.textContent === p.y) b.className = 'right'; else if (+b.textContent === y) b.className = 'wrong';
      });
      side.replaceChild(step(), side.firstChild);
      mount.appendChild(postmark(p.y, good ? 'RIGHT!' : 'OH WELL')); quiz.classList.add('landed');
      var said = el('p', '', good ? 'Right on the postmark: ' + p.y + '.' : 'Not this time. It is from ' + p.y + '.'); said.setAttribute('role', 'status');
      var what = el('p'); what.appendChild(link(page(p.i), p.t));
      var next = el('button', 'next', at < 4 ? 'Next stamp' : 'See my score'); next.type = 'button';
      next.addEventListener('click', function () { at++; if (at < 5) ask(true); else finish(); });
      side.appendChild(said); side.appendChild(what); side.appendChild(next); next.focus({ preventScroll: true });
      if (next.getBoundingClientRect().bottom > innerHeight) next.scrollIntoView({ block: 'end' });
    }
    function finish() {
      var n = marks.filter(Boolean).length, box = el('div', 'done');
      var verse = n === 5 ? ['Five for five, a perfect run,', 'you read those years like the morning sun!'] :
        n > 2 ? ['A sharp eye and a steady pace,', 'you kept right up in the stamping race!'] :
        ['The years galloped by in a cloud of dust,', 'come back tomorrow, in you we trust!'];
      quiz.classList.remove('landed'); quiz.textContent = '';
      var s = el('p', 'score', n + ' out of 5'); s.tabIndex = -1; box.appendChild(s);
      var r = el('p', 'rhyme', verse[0]); r.appendChild(el('br')); r.appendChild(document.createTextNode(verse[1])); r.appendChild(el('br')); r.appendChild(document.createTextNode('- StampedeUSA')); box.appendChild(r);
      var share = el('button', 'next', 'Share my score'); share.type = 'button';
      share.addEventListener('click', function () {
        var words = 'StampedeUSA Daily Five: ' + n + ' out of 5 ' + marks.map(function (m) { return m ? '\uD83D\uDFEA' : '\u2B1C'; }).join('') + ' Can you guess the years?';
        var url = 'https://www.stampedestamps.store/play.html';
        if (navigator.share) navigator.share({ text: words, url: url }).catch(function () {});
        else if (navigator.clipboard) navigator.clipboard.writeText(words + ' ' + url).then(function () { share.textContent = 'Copied. Paste it anywhere'; }, function () { share.textContent = 'Could not copy'; });
      });
      var more = el('button', 'next', 'Play five more'); more.type = 'button';
      more.addEventListener('click', function () { extra++; deal(); ask(true); });
      box.appendChild(share); box.appendChild(more);
      box.appendChild(el('p', '', 'The stamps you met, all on our shelf:'));
      var ul = el('ul', 'recap');
      five.forEach(function (p) { var li = el('li'); li.appendChild(link(page(p.i), p.t)); ul.appendChild(li); });
      box.appendChild(ul); quiz.appendChild(box); s.focus({ preventScroll: true });
    }
    if (pool.length < 10) throw new Error('too few');
    deal(); ask(false);
  }).catch(function () { quiz.textContent = 'The game could not load. Please refresh the page to try again.'; });

  /* ---- stamps from your birth year ---- */
  var yr = document.getElementById('yr'), found = document.getElementById('found');
  if (yr && found) {
    var mo = document.getElementById('mo'), dy = document.getElementById('dy'), turn = 0;
    document.getElementById('look').addEventListener('click', function () {
      var mine = ++turn;
      load('years.json').then(function (d) { if (mine === turn) draw(d); })
        .catch(function () { if (mine === turn) found.textContent = 'The stamp list could not load. Please try again.'; });
    });
    var name = function (s) { return 'Scott #' + s[0] + ' ' + s[1]; };
    var line = function (s, more) {
      var li = el('li');
      li.appendChild(s[2] ? link(s[2], name(s)) : document.createTextNode(name(s)));
      if (more) li.appendChild(document.createTextNode(more));
      return li;
    };
    var nearest = function (days, m, dd) {
      for (var i = 0; i < 183; i++) for (var k = 0; k < 2; k++) {
        var t = new Date(2024, m - 1, dd + (k ? i : -i)), key = (t.getMonth() + 1) + '-' + t.getDate();
        if (days[key]) return { off: i, on: MONTHS[t.getMonth()] + ' ' + t.getDate(), list: days[key] };
      }
      return null;
    };
    var draw = function (d) {
      var y = yr.value, all = d.years[y] || [], pics = all.filter(function (s) { return s[3]; }), rest = all.filter(function (s) { return !s[3]; });
      found.textContent = '';
      var h = el('h3', '', all.length ? 'Class of ' + y + ': ' + all.length + (all.length === 1 ? ' U.S. stamp' : ' U.S. stamps') + ' in our list' : 'No U.S. stamps in our list for ' + y);
      h.tabIndex = -1; found.appendChild(h);
      if (pics.length) {
        var ul = el('ul', 'pics');
        pics.slice(0, 12).forEach(function (s) {
          var li = el('li'), st = el('div', 'st'), img = new Image(), b = el('b');
          img.src = s[3]; img.alt = name(s); img.loading = 'lazy'; st.appendChild(img); li.appendChild(st);
          b.appendChild(s[2] ? link(s[2], name(s)) : document.createTextNode(name(s))); li.appendChild(b);
          var by = el('small'); by.appendChild(s[5] ? link(s[5], s[4]) : document.createTextNode(s[4])); li.appendChild(by); ul.appendChild(li);
        });
        found.appendChild(ul); rest = pics.slice(12).concat(rest);
      }
      if (rest.length) {
        var list = el('ul', 'plain'); rest.forEach(function (s) { list.appendChild(line(s)); });
        if (rest.length > 12) { var det = el('details'); det.appendChild(el('summary', '', (pics.length ? 'And ' + rest.length + ' more from ' : 'See all ' + rest.length + ' from ') + y)); det.appendChild(list); det.open = !pics.length; found.appendChild(det); }
        else found.appendChild(list);
      }
      if (mo.value && dy.value) {
        var real = new Date(2024, mo.value - 1, dy.value), me = MONTHS[mo.value - 1] + ' ' + dy.value;
        if (real.getMonth() !== mo.value - 1) found.appendChild(el('p', 'note', me + ' is not on the calendar, so we skipped the birthday match.'));
        else {
          var n = nearest(d.days, +mo.value, +dy.value);
          if (n) {
            found.appendChild(el('h3', '', n.off ? 'Your nearest stamp birthday: ' + n.on : 'These stamps share your birthday, ' + me));
            var twins = el('ul', 'plain'); n.list.forEach(function (s) { twins.appendChild(line(s, ', issued in ' + s[3])); }); found.appendChild(twins);
          }
        }
      }
      var p = el('p', 'note'); p.appendChild(link('/research.html?q=' + y, 'Search everything we have on ' + y)); found.appendChild(p);
      h.focus({ preventScroll: true }); h.scrollIntoView({ block: 'nearest' });
    };
  }
})();
