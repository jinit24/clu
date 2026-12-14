(() => {
  'use strict';
  const { years, us, uk } = window.BOND_YIELD_DATA;
  const reduceMotion = window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  // Draw a responsive, keyboard-focusable chart using the embedded source data.
  const svgNS = 'http://www.w3.org/2000/svg';
  const chartW = 1000, chartH = 380, maxYield = 5, padX = 12, padTop = 12, padBottom = 8;
  let visibleIndices = years.map((_, i) => i);
  const xFor = i => {
    const position = visibleIndices.indexOf(i);
    return position < 0 ? -1000 : padX + position * (chartW - 2 * padX) / Math.max(1, visibleIndices.length - 1);
  };
  const yFor = value => padTop + (maxYield - value) * (chartH - padTop - padBottom) / maxYield;
  const makePath = values => values.map((value, i) => `${i ? 'L' : 'M'}${xFor(i).toFixed(1)},${yFor(value).toFixed(1)}`).join(' ');
  const makeArea = values => `${makePath(values)} L${xFor(values.length - 1)},${chartH - padBottom} L${xFor(0)},${chartH - padBottom} Z`;
  const defaultPaths = {
    us: { line: makePath(us), area: makeArea(us) },
    uk: { line: makePath(uk), area: makeArea(uk) }
  };
  document.getElementById('usPath').setAttribute('d', makePath(us));
  document.getElementById('ukPath').setAttribute('d', makePath(uk));
  document.getElementById('usArea').setAttribute('d', makeArea(us));
  document.getElementById('ukArea').setAttribute('d', makeArea(uk));
  const tooltip = document.getElementById('chartTooltip');
  const chartMain = document.querySelector('.chart-main');
  const addPoints = (values, series, label, pointClass) => {
    const group = document.getElementById(`${series}Points`);
    values.forEach((value, i) => {
      const circle = document.createElementNS(svgNS, 'circle');
      circle.setAttribute('cx', xFor(i)); circle.setAttribute('cy', yFor(value));
      circle.setAttribute('r', '5'); circle.setAttribute('class', `chart-point ${pointClass}`);
      circle.dataset.yearIndex = String(i);
      circle.setAttribute('tabindex', '0');
      circle.setAttribute('aria-label', `${years[i]} ${label}: ${value.toFixed(3)} percent`);
      const show = () => {
        if (activeRange !== '10' && !selectedYears(activeRange).includes(i)) return;
        tooltip.innerHTML = `<strong>${years[i]}</strong><br>US &nbsp; ${us[i].toFixed(3)}%<br>UK &nbsp; ${uk[i].toFixed(3)}%`;
        tooltip.style.display = 'block';
        const rect = chartMain.getBoundingClientRect();
        const x = (xFor(i) / chartW) * rect.width;
        const y = (yFor(value) / chartH) * (rect.height - 24);
        tooltip.style.left = `${Math.max(0, Math.min(rect.width - 130, x + (i > 6 ? -115 : 12)))}px`;
        tooltip.style.top = `${Math.max(0, y - 20)}px`;
      };
      circle.addEventListener('mouseenter', show);
      circle.addEventListener('focus', show);
      circle.addEventListener('mouseleave', () => { if (!circle.matches(':focus')) tooltip.style.display = 'none'; });
      circle.addEventListener('blur', () => { tooltip.style.display = 'none'; });
      group.appendChild(circle);
    });
  };
  addPoints(us, 'us', 'US 10-year Treasury yield', 'us-point');
  addPoints(uk, 'uk', 'UK 10-year government bond yield', 'uk-point');
  const xAxis = document.getElementById('xAxis');
  years.forEach((year, i) => {
    const tick = document.createElement('span'); tick.textContent = year;
    if (window.innerWidth <= 480 && i % 2 !== 0 && i !== years.length - 1) tick.style.visibility = 'hidden';
    xAxis.appendChild(tick);
  });

  // Populate the transparent annual values table from the exact plotted series.
  const table = document.getElementById('annualTable');
  years.forEach((year, i) => {
    const tr = document.createElement('tr');
    const spread = uk[i] - us[i];
    const vals = [year, `${us[i].toFixed(3)}%`, `${uk[i].toFixed(3)}%`, `${spread >= 0 ? '+' : ''}${spread.toFixed(3)} pp`];
    vals.forEach((val, j) => { const td = document.createElement('td'); td.textContent = val; if (j === 3) td.style.color = spread >= 0 ? '#b96549' : '#355a48'; tr.appendChild(td); });
    table.appendChild(tr);
  });

  // Repayment mortgage calculator. This is illustrative only and does not equate
  // government bond yields with actual mortgage products.
  const amountInput = document.getElementById('loanAmount');
  const rateInput = document.getElementById('rateChange');
  const termInput = document.getElementById('termYears');
  const gbp0 = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP', maximumFractionDigits: 0 });
  const gbp2 = new Intl.NumberFormat('en-GB', { style: 'currency', currency: 'GBP', minimumFractionDigits: 2, maximumFractionDigits: 2 });
  const payment = (principal, annualRate, yearsRemaining) => {
    const n = yearsRemaining * 12, monthlyRate = annualRate / 1200;
    if (monthlyRate === 0) return principal / n;
    return principal * monthlyRate / (1 - Math.pow(1 + monthlyRate, -n));
  };
  const updateCalculator = () => {
    const principal = Number(amountInput.value);
    const rateRise = Number(rateInput.value);
    const term = Number(termInput.value);
    // Compare an illustrative 4% starting rate with the selected rate increase.
    const before = payment(principal, 4, term);
    const after = payment(principal, 4 + rateRise, term);
    const delta = after - before;
    document.getElementById('amountOut').textContent = gbp0.format(principal);
    document.getElementById('rateOut').textContent = `+${rateRise.toFixed(2)}%`;
    document.getElementById('termOut').textContent = `${term} years`;
    document.getElementById('monthlyImpact').innerHTML = `+£<span>${Math.round(delta).toLocaleString('en-GB')}</span>`;
    document.getElementById('beforePayment').textContent = gbp2.format(before);
    document.getElementById('afterPayment').textContent = gbp2.format(after);
    document.getElementById('annualImpact').textContent = gbp2.format(delta * 12);
    const monthlyOutput = document.getElementById('monthlyImpact');
    monthlyOutput.classList.remove('updated');
    requestAnimationFrame(() => monthlyOutput.classList.add('updated'));
    [amountInput, rateInput, termInput].forEach(input => {
      const min = Number(input.min), max = Number(input.max), value = Number(input.value);
      const pct = (value - min) / (max - min) * 100;
      input.style.background = `linear-gradient(90deg,var(--green) ${pct}%,#d1d2c8 ${pct}%)`;
    });
  };
  [amountInput, rateInput, termInput].forEach(input => input.addEventListener('input', updateCalculator));
  updateCalculator();

  // Progressive reveal; content remains visible for no-JS and reduced motion.
  const revealItems = document.querySelectorAll('.reveal');
  if ('IntersectionObserver' in window && !reduceMotion) {
    const observer = new IntersectionObserver(entries => entries.forEach(entry => {
      if (entry.isIntersecting) { entry.target.classList.add('is-visible'); observer.unobserve(entry.target); }
    }), { threshold: 0.12 });
    revealItems.forEach(item => observer.observe(item));
  } else revealItems.forEach(item => item.classList.add('is-visible'));

  // Reading progress and sticky-nav behavior.
  const progress = document.querySelector('.reading-progress span');
  const updateProgress = () => {
    const available = document.documentElement.scrollHeight - window.innerHeight;
    progress.style.width = `${available > 0 ? window.scrollY / available * 100 : 0}%`;
  };
  window.addEventListener('scroll', updateProgress, { passive: true });
  updateProgress();

  const menuButton = document.querySelector('.menu-toggle');
  const navLinks = document.querySelector('.nav-links');
  menuButton.addEventListener('click', () => {
    const open = menuButton.getAttribute('aria-expanded') !== 'true';
    menuButton.setAttribute('aria-expanded', String(open));
    navLinks.classList.toggle('open', open);
  });
  navLinks.querySelectorAll('a').forEach(link => link.addEventListener('click', () => {
    navLinks.classList.remove('open'); menuButton.setAttribute('aria-expanded', 'false');
  }));
  menuButton.addEventListener('keydown', event => { if (event.key === 'Escape') { navLinks.classList.remove('open'); menuButton.setAttribute('aria-expanded', 'false'); } });

  // Chart controls: isolate series, zoom to a meaningful period, and expand
  // the chart into a dismissible focus-friendly presentation layer.
  const chartCard = document.querySelector('.chart-card');
  const chartBackdrop = document.querySelector('.chart-backdrop');
  const expandButton = document.querySelector('.chart-fullscreen');
  const setExpanded = expanded => {
    chartCard.classList.toggle('is-expanded', expanded);
    chartBackdrop.classList.toggle('is-visible', expanded);
    chartBackdrop.setAttribute('aria-hidden', String(!expanded));
    document.body.classList.toggle('modal-open', expanded);
    expandButton.setAttribute('aria-pressed', String(expanded));
    expandButton.setAttribute('aria-label', expanded ? 'Close expanded chart' : 'Expand chart');
    expandButton.textContent = expanded ? '×' : '⤢';
    if (expanded) {
      chartCard.dataset.previousFocus = document.activeElement === expandButton ? 'expand' : '';
      document.addEventListener('keydown', trapChartFocus);
      expandButton.focus();
    } else {
      document.removeEventListener('keydown', trapChartFocus);
      if (chartCard.dataset.previousFocus === 'expand') expandButton.focus();
    }
  };
  const trapChartFocus = event => {
    if (event.key !== 'Tab' || !chartCard.classList.contains('is-expanded')) return;
    const focusable = [...chartCard.querySelectorAll('button:not([disabled]), a[href], input:not([disabled]), [tabindex="0"]')].filter(el => el.offsetParent !== null);
    const first = focusable[0], last = focusable.at(-1);
    if (event.shiftKey && document.activeElement === first) { event.preventDefault(); last.focus(); }
    else if (!event.shiftKey && document.activeElement === last) { event.preventDefault(); first.focus(); }
  };
  expandButton.addEventListener('click', () => setExpanded(!chartCard.classList.contains('is-expanded')));
  chartBackdrop.addEventListener('click', () => setExpanded(false));
  document.addEventListener('keydown', event => {
    if (event.key === 'Escape' && chartCard.classList.contains('is-expanded')) {
      setExpanded(false);
    }
  });

  document.querySelectorAll('.series-toggle').forEach(button => {
    button.addEventListener('click', () => {
      const visible = button.getAttribute('aria-pressed') !== 'true';
      button.setAttribute('aria-pressed', String(visible));
      const series = button.dataset.series;
      document.getElementById(`${series}Path`).classList.toggle('series-hidden', !visible);
      document.getElementById(`${series}Area`).classList.toggle('series-hidden', !visible);
      document.getElementById(`${series}Points`).classList.toggle('series-hidden', !visible);
      [...document.getElementById(`${series}Points`).children].forEach(point => point.setAttribute('tabindex', visible && point.style.display !== 'none' ? '0' : '-1'));
    });
  });

  let activeRange = '10';
  const selectedYears = range => {
    if (range === '10') return years.map((_, i) => i);
    if (range === '5') return years.map((_, i) => i).filter(i => years[i] >= years.at(-1) - 4);
    return years.map((_, i) => i).filter(i => years[i] >= 2020);
  };
  const insight = document.getElementById('chartInsight');
  const insightPeriod = document.getElementById('insightPeriod');
  document.querySelectorAll('.chart-range button').forEach(button => {
    button.addEventListener('click', () => {
      document.querySelectorAll('.chart-range button').forEach(item => item.setAttribute('aria-pressed', String(item === button)));
      activeRange = button.dataset.range;
      const indices = selectedYears(button.dataset.range);
      const first = indices[0], last = indices.at(-1);
      const usRise = (us[last] - us[first]).toFixed(2);
      const ukRise = (uk[last] - uk[first]).toFixed(2);
      const lead = uk[last] >= us[last] ? 'UK' : 'US';
      const cross = years.find((year, i) => year >= years[first] && uk[i] > us[i]);
      const crossoverText = cross ? ` The UK series first moved above the US in ${cross}.` : '';
      insight.innerHTML = `<b>${years[first]}–${years[last]}: the story in the selected window.</b> The US annual average changed ${Number(usRise) >= 0 ? '+' : ''}${usRise} percentage points; the UK changed ${Number(ukRise) >= 0 ? '+' : ''}${ukRise} points. The ${lead} yield was higher at the end of this window.${crossoverText}`;
      insightPeriod.textContent = `${years[first]} → ${years[last]}`;
      const selected = new Set(indices);
      visibleIndices = indices;
      ['us','uk'].forEach(series => {
        const values = series === 'us' ? us : uk;
        const subset = indices.map(i => values[i]);
        const path = subset.map((value, i) => `${i ? 'L' : 'M'}${xFor(indices[i]).toFixed(1)},${yFor(value).toFixed(1)}`).join(' ');
        document.getElementById(`${series}Path`).setAttribute('d', button.dataset.range === '10' ? defaultPaths[series].line : path);
        document.getElementById(`${series}Area`).setAttribute('d', button.dataset.range === '10' ? defaultPaths[series].area : `${path} L${xFor(last)},${chartH-padBottom} L${xFor(first)},${chartH-padBottom} Z`);
        [...document.getElementById(`${series}Points`).children].forEach((point, i) => {
          point.style.display = selected.has(i) ? '' : 'none';
          point.setAttribute('cx', xFor(i));
          point.setAttribute('tabindex', selected.has(i) ? '0' : '-1');
        });
      });
      [...xAxis.children].forEach((tick, i) => {
        tick.style.display = selected.has(i) ? '' : 'none';
        tick.style.visibility = 'visible';
      });
    });
  });
})();
