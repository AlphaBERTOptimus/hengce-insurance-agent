fetch("/api/me").then(function (r) { return r.json(); }).then(function (me) {
  if (!me || !me.logged_in) return;
  var nav = document.getElementById("site-nav");
  var login = document.getElementById("nav-login") || (nav && nav.querySelector('a[href="/login"]'));
  var account = document.getElementById("nav-account");
  if (!account && nav && login) {
    account = document.createElement("a");
    account.href = "/account";
    account.id = "nav-account";
    account.textContent = "我的账户";
    nav.insertBefore(account, login);
  }
  if (account) account.hidden = false;
  if (login) login.hidden = true;
  var register = nav && nav.querySelector('a[href="/register"]');
  if (register) register.hidden = true;
}).catch(function () {});
