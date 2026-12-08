/* 人机校验图。冷启动时接口可能要几十秒，先显示说明，再按间隔重试，失败后要点击重试。 */
(function () {
  function wait(ms) {
    return new Promise(function (resolve) { setTimeout(resolve, ms); });
  }
  function fetchJson(url, ms) {
    var ctrl = new AbortController();
    var timer = setTimeout(function () { ctrl.abort(); }, ms);
    return fetch(url, {signal: ctrl.signal}).then(function (r) {
      if (!r.ok) throw new Error('http');
      return r.json();
    }).finally(function () { clearTimeout(timer); });
  }
  function loadImage(img, src) {
    return new Promise(function (resolve, reject) {
      img.onload = function () { resolve(); };
      img.onerror = function () { reject(new Error('img')); };
      img.src = src;
    });
  }
  function hide(img) {
    img.hidden = true;
    img.removeAttribute('src');
    img.alt = '';
  }
  window.mountCaptcha = function (opts) {
    var img = document.getElementById(opts.img);
    var status = document.getElementById(opts.status);
    var button = document.getElementById(opts.button);
    var capId = '';
    var busy = false;
    function setStatus(text) {
      if (!status) return;
      status.textContent = text || '';
      status.hidden = !text;
    }
    function attempt() {
      return fetchJson('/api/captcha', 12000).then(function (d) {
        if (!d || !d.id || !d.image) throw new Error('body');
        return loadImage(img, d.image).then(function () {
          capId = d.id;
          img.hidden = false;
          img.alt = '校验字符图片';
          setStatus('');
        });
      });
    }
    function load() {
      if (busy) return Promise.resolve();
      busy = true;
      capId = '';
      hide(img);
      setStatus('验证码加载中…服务可能正在唤醒，约30秒');
      var gaps = [0, 3000, 8000, 15000];
      var i = 0;
      function next() {
        var gap = gaps[i];
        i += 1;
        return wait(gap).then(attempt).then(function () { return true; }).catch(function () {
          hide(img);
          if (i < gaps.length) return next();
          setStatus('验证码加载失败，点击重试');
          return false;
        });
      }
      return next().finally(function () { busy = false; });
    }
    if (button) button.addEventListener('click', function () { load(); });
    load();
    return {id: function () { return capId; }, reload: load};
  };
})();
