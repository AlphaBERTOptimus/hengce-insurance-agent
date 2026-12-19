fetch("/api/me").then(function (r) { return r.json(); }).then(function (me) {
  if (!me || !me.logged_in) return;
  var account = document.getElementById("nav-account");
  var login = document.getElementById("nav-login");
  if (account) account.hidden = false;
  if (login) login.hidden = true;
}).catch(function () {});
