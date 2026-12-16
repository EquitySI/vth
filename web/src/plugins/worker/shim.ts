/** `vth` in a worker plugin (Spec 41 section 8.8; the plan of PLG-47, Answer 1): the promise API of the iframe shim
 *  (`js_plugins.SHIM_SOURCE`) over the worker's own `postMessage`, plus `vth.ui.getQuery()`, `vth.view.render(tree)` and
 *  `vth.view.onEvent(cb)`. The bridge relays text only, so every message is a JSON string both ways.
 *
 *  The tab starts the worker from `PRELUDE + WORKER_SHIM + <the plugin's text>`: the prelude runs first (the WebRTC
 *  guard, the answer to the host's ping), then this, then the plugin. It keeps its own `postMessage`, `JSON.parse` and
 *  `JSON.stringify`, so a plugin that replaces them later changes nothing here. It holds no address and reads nothing:
 *  every answer comes from the host through the bridge. An uncaught error ends the worker (the bridge says `crashed`);
 *  an unhandled rejection is reported as an `error` event, which the host also treats as a crash. */
export const WORKER_SHIM =
  "(function(g){" +
  '"use strict";' +
  'var P="vth.plugin.v1",n=0,pending={},subs={},themeCbs=[],retryCbs=[],viewCbs=[];' +
  "var post=g.postMessage.bind(g),parse=JSON.parse,text=JSON.stringify;" +
  "function out(m){m.protocol=P;post(text(m))}" +
  'function report(event,data){try{out({event:event,data:String(data).slice(0,500)})}catch(x){}}' +
  "function send(method,params){return new Promise(function(resolve,reject){var id=++n;pending[id]={resolve:resolve,reject:reject};" +
  "var m={id:id,method:method};if(params!==undefined)m.params=params;out(m)})}" +
  "function watch(method,q,cb){return send(method,q).then(function(id){if(typeof cb===\"function\")subs[id]=cb;return id})}" +
  "function stop(method,id){delete subs[id];return send(method,{subscription:id})}" +
  'g.addEventListener("message",function(e){var d=e.data,m;if(typeof d!=="string")return;try{m=parse(d)}catch(x){return}' +
  "if(m===null||typeof m!==\"object\"||m.protocol!==P)return;" +
  'if(typeof m.id==="number"){var p=pending[m.id];if(!p)return;delete pending[m.id];' +
  "if(m.error){var err=new Error(String(m.error.message));err.code=m.error.code;p.reject(err)}else p.resolve(m.result);return}" +
  'if(/^(bar|system|usage|broker)$/.test(m.event)&&typeof m.subscription==="string"&&subs[m.subscription])subs[m.subscription](m.data);' +
  'else if(m.event==="theme")themeCbs.forEach(function(cb){cb(m.data)});' +
  'else if(m.event==="retry")retryCbs.forEach(function(cb){cb()});' +
  'else if(m.event==="view.event")viewCbs.forEach(function(cb){cb(m.data)})});' +
  'g.addEventListener("unhandledrejection",function(e){report("error",e.reason&&e.reason.message||e.reason)});' +
  "g.vth={" +
  'hello:function(){return send("hello")},' +
  'market:{datasets:function(){return send("market.datasets")},history:function(q){return send("market.history",q)},' +
  'subscribe:function(q,cb){return watch("market.subscribe",q,cb)},unsubscribe:function(id){return stop("market.unsubscribe",id)}},' +
  'system:{sample:function(q){return send("system.sample",q)},subscribe:function(q,cb){return watch("system.subscribe",q,cb)},' +
  'unsubscribe:function(id){return stop("system.unsubscribe",id)}},' +
  'usage:{summary:function(q){return send("usage.summary",q)},subscribe:function(q,cb){return watch("usage.subscribe",q,cb)},' +
  'unsubscribe:function(id){return stop("usage.unsubscribe",id)}},' +
  'broker:{accounts:function(){return send("broker.accounts")},snapshot:function(q){return send("broker.snapshot",q)},' +
  'quote:function(q){return send("broker.quote",q)},subscribe:function(q,cb){return watch("broker.subscribe",q,cb)},' +
  'unsubscribe:function(id){return stop("broker.unsubscribe",id)}},' +
  'ui:{setTitle:function(t){return send("ui.setTitle",{text:t})},setStatus:function(s){return send("ui.setStatus",s)},' +
  'setQuery:function(p){return send("ui.setQuery",{params:p})},getQuery:function(){return send("ui.getQuery")},' +
  "onTheme:function(cb){themeCbs.push(cb)},onRetry:function(cb){retryCbs.push(cb)}}," +
  'view:{render:function(tree){return send("view.render",{tree:tree})},onEvent:function(cb){viewCbs.push(cb)}}' +
  "};" +
  "})(self);\n";
