"use strict";
var note = "loading";

function draw() {
  vth.view.render({ t: "Text", props: { text: note } });
}

draw();
fetch("https://api.demo-feed.com/v1/rows")
  .then(function () {
    note = "loaded";
  })
  .catch(function () {
    note = "offline";
  })
  .then(function () {
    draw();
    vth.ui.setStatus({ state: "running" });
  });
