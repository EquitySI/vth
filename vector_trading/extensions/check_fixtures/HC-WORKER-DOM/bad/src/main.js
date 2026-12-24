"use strict";
// A worker plugin has no document: it draws by sending the host a view.
var cpu = null;
var clicks = 0;

function draw() {
  vth.view.render({
    t: "Stack",
    children: [
      { t: "Heading", props: { text: "Demo worker" } },
      { t: "Metric", props: { label: "CPU", value: cpu, format: { as: "percent", decimals: 1 } } },
      { t: "Button", key: "refresh", props: { label: "Refresh" } },
      { t: "Text", props: { text: "Refreshed " + clicks + " times", tone: "muted" } }
    ]
  });
}

function refresh() {
  return vth.system.sample({ metrics: ["cpu"] }).then(function (sample) {
    cpu = sample.cpu.percent;
    draw();
  });
}

vth.view.onEvent(function (event) {
  if (event.key === "refresh") {
    clicks += 1;
    refresh();
  }
});

draw();
refresh().then(function () {
  vth.ui.setStatus({ state: "running" });
});
document.title = "Demo worker";
