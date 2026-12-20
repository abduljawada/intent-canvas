/* Mobile markets dashboard: sparklines + snapshot timestamp.
   Data is a static sample; nothing here fetches or claims live prices. */
(function () {
  'use strict';

  var W = 300;
  var H = 52;
  var PAD = 4;

  var CHARTS = [
    { id: 'goldSpark', value: '#b8860b', series: [2612, 2619, 2608, 2624, 2633, 2621, 2639, 2631, 2642, 2648.3] },
    { id: 'spxSpark', value: '#d93025', series: [5972, 5961, 5968, 5952, 5946, 5954, 5939, 5943, 5930.85] },
    { id: 'btcSpark', value: '#1a7f37', series: [91500, 92400, 91050, 93100, 94050, 92600, 94800, 95750, 96420] }
  ];

  function draw(svg, values, color) {
    if (!svg || values.length < 2) return;

    var min = Math.min.apply(null, values);
    var max = Math.max.apply(null, values);
    var span = max - min || 1;

    var points = values.map(function (v, i) {
      var x = PAD + (i * (W - PAD * 2)) / (values.length - 1);
      var y = PAD + (1 - (v - min) / span) * (H - PAD * 2);
      return [x, y];
    });

    var line = points.map(function (p, i) {
      return (i ? 'L' : 'M') + p[0].toFixed(1) + ' ' + p[1].toFixed(1);
    }).join(' ');

    var area = line + ' L' + (W - PAD) + ' ' + H + ' L' + PAD + ' ' + H + ' Z';
    var gradientId = svg.id + 'Fill';
    var NS = 'http://www.w3.org/2000/svg';

    function el(name, attrs) {
      var node = document.createElementNS(NS, name);
      Object.keys(attrs).forEach(function (key) { node.setAttribute(key, attrs[key]); });
      return node;
    }

    var defs = el('defs', {});
    var gradient = el('linearGradient', { id: gradientId, x1: '0', y1: '0', x2: '0', y2: '1' });
    gradient.appendChild(el('stop', { offset: '0', 'stop-color': color, 'stop-opacity': '.22' }));
    gradient.appendChild(el('stop', { offset: '1', 'stop-color': color, 'stop-opacity': '0' }));
    defs.appendChild(gradient);

    svg.replaceChildren(
      defs,
      el('path', { d: area, fill: 'url(#' + gradientId + ')' }),
      el('path', {
        d: line, fill: 'none', stroke: color, 'stroke-width': '2',
        'stroke-linecap': 'round', 'stroke-linejoin': 'round', 'vector-effect': 'non-scaling-stroke'
      })
    );
  }

  CHARTS.forEach(function (chart) {
    draw(document.getElementById(chart.id), chart.series, chart.value);
  });

  var asOf = document.getElementById('asOf');
  if (asOf) {
    var now = new Date();
    var when = now.toLocaleDateString(undefined, { weekday: 'short', day: 'numeric', month: 'short' }) +
      ' · ' + now.toLocaleTimeString(undefined, { hour: '2-digit', minute: '2-digit' });
    asOf.textContent = 'as of ' + when;
  }
})();
