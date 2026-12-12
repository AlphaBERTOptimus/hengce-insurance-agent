/* 本机案例的读写。界面和计算不放在这里。 */
(function () {
  const KEY = "hengce.gap.workbench.v1";
  function read() {
    try { return localStorage.getItem(KEY); } catch (err) { return null; }
  }
  function write(text) {
    try {
      localStorage.setItem(KEY, text);
      return "";
    } catch (err) {
      return "未能保存。这台浏览器没有写下案例。已导出的文件可以再导入。";
    }
  }
  function remove() {
    try { localStorage.removeItem(KEY); return ""; }
    catch (err) { return "未能保存。清除没有写进这台浏览器。"; }
  }
  window.GapStore = { key: KEY, read: read, write: write, remove: remove };
})();
