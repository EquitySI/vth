"use strict";
vth.market.datasets().then(function (rows) {
  var list = document.getElementById("list");
  rows.forEach(function (row) {
    var item = document.createElement("li");
    item.textContent = row.id;
    list.appendChild(item);
  });
  vth.ui.setStatus({ state: "running" });
});
