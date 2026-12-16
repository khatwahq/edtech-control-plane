(() => {
  'use strict';
  const titles = { landing: 'Landing page', student: 'Student home', staff: 'Staff home' };
  const hex = /^#[0-9a-fA-F]{6}$/;
  const isObject = value => value !== null && typeof value === 'object' && !Array.isArray(value);
  const hasKey = (object, key) => Object.prototype.hasOwnProperty.call(object, key);
  const post = (type, fields) => window.parent.postMessage(
    Object.assign({ type: 'khatwa.preview.' + type, v: 1 }, fields), '*'
  );
  let highestSeq = -Infinity;

  function validate(brand) {
    if (!isObject(brand)) return [{ path: 'brand', message: 'Brand must be an object.' }];
    const problems = [];
    if (!isObject(brand.name) || typeof brand.name.primary !== 'string' || !brand.name.primary.length) {
      problems.push({ path: 'name.primary', message: 'Enter a primary name.' });
    }
    ['primary', 'accent'].forEach(key => {
      const color = isObject(brand.colors) && brand.colors[key];
      if (typeof color !== 'string' || !hex.test(color)) {
        problems.push({ path: 'colors.' + key, message: 'Enter a six-digit hex color.' });
      }
    });
    return problems;
  }

  function draw(brand, assets, theme, page) {
    const { name, colors, meta } = brand;
    const root = document.documentElement;
    root.lang = meta && typeof meta.lang === 'string' ? meta.lang : 'en';
    root.dir = meta && typeof meta.dir === 'string' ? meta.dir : 'ltr';

    const dark = theme === 'dark';
    const background = dark ? '#111827' : '#ffffff';
    const body = document.body;
    body.style.backgroundColor = background;
    body.style.color = dark ? '#ffffff' : '#111827';
    body.style.minHeight = page === 'landing' ? '600px' : '400px';

    const header = document.querySelector('header');
    header.style.backgroundColor = page === 'staff' ? background : colors.primary;
    header.style.color = page === 'staff' && !dark ? colors.primary : '#ffffff';
    document.getElementById('primary').textContent = name.primary;
    const accent = document.getElementById('accent');
    accent.textContent = typeof name.accent === 'string' ? name.accent : '';
    accent.style.color = colors.accent;

    const previousLogo = header.querySelector('img');
    if (previousLogo) header.removeChild(previousLogo);
    const logoPath = brand.assets && brand.assets.logoDark;
    const logoUrl = typeof logoPath === 'string' && isObject(assets) && hasKey(assets, logoPath)
      ? assets[logoPath] : '';
    if (typeof logoUrl === 'string' && /^data:image\/[^;,\s]+;base64,/i.test(logoUrl)) {
      const logo = document.createElement('img');
      logo.alt = '';
      logo.src = logoUrl;
      header.insertBefore(logo, header.firstChild);
    }

    document.querySelector('h1').textContent = titles[page];
    const card = document.querySelector('article');
    card.style.borderColor = '';
    if (typeof colors.secondary === 'string') card.style.borderColor = colors.secondary;
    document.getElementById('preview').hidden = false;
  }

  window.addEventListener('message', event => {
    const { data } = event;
    if (event.source !== window.parent || !isObject(data) || data.v !== 1 ||
        data.type !== 'khatwa.preview.render') return;

    const { seq, brand, assets, theme, page } = data;
    if (!Number.isInteger(seq) || seq <= highestSeq || typeof page !== 'string' ||
        !hasKey(titles, page) || (theme !== 'light' && theme !== 'dark')) return;
    highestSeq = seq;

    const problems = validate(brand);
    if (problems.length) {
      post('error', { seq, problems });
      return;
    }
    draw(brand, assets, theme, page);
    post('rendered', { seq });
    post('size', { seq, height: document.documentElement.scrollHeight });
  });

  window.addEventListener('load', () => post('ready', { pages: Object.keys(titles) }));
})();
