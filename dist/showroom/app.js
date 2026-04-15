(function () {

  "use strict";

  var main = document.getElementById("main");

  var catalog = null;
  var slugIndex = {};
  var searchableItems = [];
  var allForms = [];
  var allMaterials = [];
  var allKategorien = [];
  var allTypen = [];
  var allBrandNames = [];
  var activeFilters = { brand: [], kategorie: [], typ: [], material: [] };
  var prevRouteView = "";

  var WISHLIST_KEY = "oas-wishlist";

  function getWishlist() {
    try {
      var data = JSON.parse(localStorage.getItem(WISHLIST_KEY));
      return Array.isArray(data) ? data : [];
    } catch (e) {
      return [];
    }
  }

  function saveWishlist(list) {
    try { localStorage.setItem(WISHLIST_KEY, JSON.stringify(list)); } catch (e) { /* quota */ }
  }

  function isWished(slug) {
    return getWishlist().indexOf(slug) !== -1;
  }

  function toggleWish(slug) {
    var list = getWishlist();
    var idx = list.indexOf(slug);
    if (idx === -1) { list.push(slug); } else { list.splice(idx, 1); }
    saveWishlist(list);
    updateWishlistUI();
  }

  function updateWishlistUI() {
    var list = getWishlist();
    var btns = document.querySelectorAll("[data-wish]");
    for (var i = 0; i < btns.length; i++) {
      var slug = btns[i].getAttribute("data-wish");
      var wished = list.indexOf(slug) !== -1;
      btns[i].classList.toggle("is-wished", wished);
      btns[i].setAttribute("aria-pressed", wished ? "true" : "false");
      btns[i].setAttribute("aria-label", wished ? "Aus Auswahl entfernen" : "Zur Auswahl hinzuf\u00fcgen");
      if (btns[i].classList.contains("card__wish")) {
        btns[i].innerHTML = wished ? SVG_HEART_FILLED : SVG_HEART_OUTLINE;
      } else {
        btns[i].textContent = wished ? "\u2713 In meiner Auswahl" : "+ Zur Auswahl hinzuf\u00fcgen";
      }
    }
    var badge = document.querySelector("[data-wishlist-badge]");
    if (badge) {
      badge.textContent = list.length ? String(list.length) : "";
      badge.classList.toggle("is-visible", list.length > 0);
    }
    var headerLabel = document.querySelector("[data-wishlist-label]");
    if (headerLabel) {
      headerLabel.textContent = "Meine Auswahl" + (list.length ? " (" + list.length + ")" : "");
    }
  }

  var SVG_HEART_OUTLINE = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"></path></svg>';
  var SVG_HEART_FILLED = '<svg viewBox="0 0 24 24" fill="currentColor" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M20.84 4.61a5.5 5.5 0 0 0-7.78 0L12 5.67l-1.06-1.06a5.5 5.5 0 0 0-7.78 7.78l1.06 1.06L12 21.23l7.78-7.78 1.06-1.06a5.5 5.5 0 0 0 0-7.78z"></path></svg>';

  function wishBtnHTML(slug) {
    var wished = isWished(slug);
    return '<button type="button" class="card__wish' + (wished ? ' is-wished' : '') +
      '" data-wish="' + esc(slug) + '" aria-pressed="' + (wished ? 'true' : 'false') +
      '" aria-label="' + (wished ? 'Aus Auswahl entfernen' : 'Zur Auswahl hinzuf\u00fcgen') + '">' +
      (wished ? SVG_HEART_FILLED : SVG_HEART_OUTLINE) + '</button>';
  }

  function wishBtnDetailHTML(slug) {
    var wished = isWished(slug);
    return '<button type="button" class="detail__wish' + (wished ? ' is-wished' : '') +
      '" data-wish="' + esc(slug) + '" aria-pressed="' + (wished ? 'true' : 'false') + '">' +
      (wished ? '\u2713 In meiner Auswahl' : '+ Zur Auswahl hinzuf\u00fcgen') + '</button>';
  }

  function bindWishButtons(rootEl) {
    if (!rootEl) return;
    rootEl.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-wish]");
      if (!btn) return;
      e.preventDefault();
      e.stopPropagation();
      var slug = btn.getAttribute("data-wish");
      if (slug) toggleWish(slug);
    });
  }

  function createWishlistSidebar() {
    if (document.querySelector("[data-wishlist-sidebar]")) return;
    var overlay = document.createElement("div");
    overlay.className = "wishlist-overlay";
    overlay.setAttribute("data-wishlist-overlay", "");
    document.body.appendChild(overlay);

    var aside = document.createElement("aside");
    aside.className = "wishlist-sidebar";
    aside.setAttribute("data-wishlist-sidebar", "");
    aside.setAttribute("aria-hidden", "true");
    aside.innerHTML =
      '<div class="wishlist-sidebar__header">' +
      '<h2 class="wishlist-sidebar__title">Meine Auswahl</h2>' +
      '<button type="button" class="wishlist-sidebar__close" data-wishlist-close aria-label="Schliessen">\u00d7</button>' +
      '</div>' +
      '<div class="wishlist-sidebar__body" data-wishlist-body></div>';
    document.body.appendChild(aside);

    overlay.addEventListener("click", function () { closeSidebar(); });
    aside.querySelector("[data-wishlist-close]").addEventListener("click", function () { closeSidebar(); });
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && aside.classList.contains("is-open")) closeSidebar();
      if (e.key === "Tab" && aside.classList.contains("is-open")) {
        var focusable = aside.querySelectorAll('button, a, input, [tabindex]:not([tabindex="-1"])');
        if (focusable.length) {
          var first = focusable[0];
          var last = focusable[focusable.length - 1];
          if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
          else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
        }
      }
    });
  }

  function openSidebar() {
    var sidebar = document.querySelector("[data-wishlist-sidebar]");
    var overlay = document.querySelector("[data-wishlist-overlay]");
    if (!sidebar) return;
    renderSidebarItems();
    sidebar.classList.add("is-open");
    sidebar.setAttribute("aria-hidden", "false");
    if (overlay) overlay.classList.add("is-open");
    document.body.classList.add("oas-wishlist-open");
    var closeBtn = sidebar.querySelector("[data-wishlist-close]");
    if (closeBtn) setTimeout(function () { closeBtn.focus(); }, 100);
  }

  function closeSidebar() {
    var sidebar = document.querySelector("[data-wishlist-sidebar]");
    var overlay = document.querySelector("[data-wishlist-overlay]");
    if (!sidebar) return;
    sidebar.classList.remove("is-open");
    sidebar.setAttribute("aria-hidden", "true");
    if (overlay) overlay.classList.remove("is-open");
    document.body.classList.remove("oas-wishlist-open");
  }

  function toggleSidebar() {
    var sidebar = document.querySelector("[data-wishlist-sidebar]");
    if (sidebar && sidebar.classList.contains("is-open")) { closeSidebar(); } else { openSidebar(); }
  }

  function renderSidebarItems() {
    var body = document.querySelector("[data-wishlist-body]");
    if (!body) return;
    var list = getWishlist();
    if (!list.length) {
      body.innerHTML =
        '<div class="wishlist-sidebar__empty">' +
        '<p>Noch keine Modelle in deiner Auswahl.</p>' +
        '<p>Klicke auf \u00ab+ Merken\u00bb bei einem Modell, um es hier zu speichern.</p>' +
        '</div>';
      return;
    }
    var html = '<ul class="wishlist-sidebar__list">';
    for (var i = 0; i < list.length; i++) {
      var item = findItem(list[i]);
      if (!item) continue;
      var thumb = item.thumb || (item.images && item.images[0]) || "";
      var title = displayModelTitle(item);
      var brand = formatBrandName(item.brand || "");
      html +=
        '<li class="wishlist-sidebar__item">' +
        '<a class="wishlist-sidebar__link" href="#' + encodeURIComponent(item.slug) + '" data-sidebar-nav>' +
        (thumb ? '<img class="wishlist-sidebar__thumb" src="' + esc(thumb) + '" alt="" width="60" height="45" loading="lazy">' : '') +
        '<span class="wishlist-sidebar__info">' +
        (brand ? '<span class="wishlist-sidebar__brand">' + esc(brand) + '</span>' : '') +
        '<span class="wishlist-sidebar__name">' + esc(title) + '</span>' +
        '</span>' +
        '</a>' +
        '<button type="button" class="wishlist-sidebar__remove" data-sidebar-remove="' + esc(item.slug) + '" aria-label="Entfernen">\u00d7</button>' +
        '</li>';
    }
    html += '</ul>';
    body.innerHTML = html;

    var navLinks = body.querySelectorAll("[data-sidebar-nav]");
    for (var n = 0; n < navLinks.length; n++) {
      navLinks[n].addEventListener("click", function () { closeSidebar(); });
    }
    var removeBtns = body.querySelectorAll("[data-sidebar-remove]");
    for (var r = 0; r < removeBtns.length; r++) {
      removeBtns[r].addEventListener("click", function () {
        var slug = this.getAttribute("data-sidebar-remove");
        if (slug) { toggleWish(slug); renderSidebarItems(); }
      });
    }
  }

  function esc(s) {

    if (s == null) return "";

    return String(s)

      .replace(/&/g, "&amp;")

      .replace(/</g, "&lt;")

      .replace(/>/g, "&gt;")

      .replace(/"/g, "&quot;");

  }

  /** Remove disambiguation suffixes from catalog titles, e.g. "Vancouver (Korrektur)" -> "Vancouver". */
  function displayModelTitle(item) {
    var t = item && item.title != null && item.title !== "" ? item.title : (item && item.id != null ? item.id : "");
    t = String(t);
    return t.replace(/\s*\((Korrektur|Sonne)\)\s*$/i, "").trim();
  }

  function getItemMeta(item) {
    var typ = "";
    var kategorie = "";
    var paras = (item && item.paragraphs) || [];
    for (var i = 0; i < paras.length; i++) {
      var low = paras[i].toLowerCase();
      if (!typ && low.indexOf("typ:") === 0) typ = paras[i].substring(4).trim();
      if (!kategorie && low.indexOf("kategorie:") === 0) kategorie = paras[i].substring(10).trim();
    }
    if (!typ) typ = "Korrektur";
    var katLabels = { "Damen": "Frau", "Herren": "Mann", "Unisex": "Unisex" };
    return { typ: typ.trim(), kategorie: katLabels[kategorie] || kategorie };
  }

  function metaBadgesHTML(item) {
    var m = getItemMeta(item);
    var html = '<div class="meta-badges">';
    if (m.typ) {
      var badgeClass = m.typ === "Sonne" ? "sun" : m.typ === "Sonne und Korrektur" ? "both" : "optical";
      html += '<span class="meta-badge meta-badge--' + badgeClass + '">' + esc(m.typ) + '</span>';
    }
    if (m.kategorie) {
      html += '<span class="meta-badge meta-badge--gender">' + esc(m.kategorie) + '</span>';
    }
    html += '</div>';
    return html;
  }

  function extractColorFromFilename(filepath) {
    if (!filepath) return "";
    var name = filepath.replace(/^.*[\/\\]/, "");
    name = name.replace(/\.[^.]+$/, "");
    name = name.replace(/\.png$/i, "");

    if (/^id_m_/i.test(name)) return "";

    var shopifyMatch = name.match(/^0_(.+?)_(C\d{1,3})_\d/);
    if (shopifyMatch) return shopifyMatch[2];

    name = name.replace(/[a-f0-9]{8}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{4}-[a-f0-9]{12}/gi, "");
    name = name.replace(/_[a-f0-9]{8,}$/gi, "");
    name = name.replace(/^AHLEM[_\-](?:SS|FW|AW)\d{2,4}[_\-]/i, "");
    name = name.replace(/^[A-Za-z]+[_\-](?:SS|FW|AW)\d{2,4}[_\-]/i, "");
    name = name.replace(/^7\d{12,}_[OS]-[A-Z]{2,4}\d{2,3}_/i, "");
    name = name.replace(/[_\-](?:OPT|SUN)[_\-]/gi, "_");
    name = name.replace(/[_\-](?:opt|sun)$/gi, "");
    name = name.replace(/[_\-](?:face|profil|front|side|detail|closeup)$/gi, "");
    name = name.replace(/[_\-](?:WEB|crop|grey|shadow|beige|white)(?:[_\-]|$)/gi, "_");
    name = name.replace(/[_\-]\d{1,2}(?:[_\-]|$)/g, "_");
    name = name.replace(/[_\-]edited(?:[_\-]\d+)?$/gi, "");
    var titleParts = name.split(/[_\-]/);
    var cleaned = [];
    for (var i = 0; i < titleParts.length; i++) {
      var part = titleParts[i].trim();
      if (!part) continue;
      if (/^\d+$/.test(part)) continue;
      if (/^[a-f0-9]{6,}$/i.test(part)) continue;
      cleaned.push(part);
    }
    if (cleaned.length <= 1) return "";
    cleaned.shift();
    var color = cleaned.join(" ").replace(/\s{2,}/g, " ").trim();
    if (color.length < 2 || color.length > 50) return "";
    return color;
  }

  function getEffectiveLabels(item) {
    if (item.imageLabels && item.imageLabels.length) return item.imageLabels;
    var imgs = item.images || [];
    if (!imgs.length) return [];
    var labels = [];
    for (var i = 0; i < imgs.length; i++) {
      labels.push(extractColorFromFilename(imgs[i]));
    }
    return labels;
  }

  var SVG_PREV = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="15 18 9 12 15 6"></polyline></svg>';

  var SVG_NEXT = '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><polyline points="9 6 15 12 9 18"></polyline></svg>';

  function formatBrandName(name) {
    if (!name) return "";
    return name
      .replace(/([a-z])([A-Z])/g, "$1 $2")
      .replace(/&/g, " & ")
      .replace(/\s{2,}/g, " ")
      .trim();
  }

  function parseHashRoute() {

    var h = window.location.hash.replace(/^#/, "").replace(/^\/+/, "");

    if (!h) return { view: "brands" };

    var parts = h.split("/").map(function (seg) {

      return seg ? decodeURIComponent(seg) : "";

    });

    var p0 = parts[0] || "";

    var p1 = parts.length > 1 ? parts[1] : "";

    if (p0 === "b" && p1) return { view: "models", brandSlug: p1 };

    if (/^brand-/.test(p0)) return { view: "brands" };

    return { view: "detail", slug: p0 };

  }

  function clearHash() {

    history.replaceState(null, "", window.location.pathname + window.location.search);

  }

  function setHashBrand(brandSlug) {

    window.location.hash = "b/" + encodeURIComponent(brandSlug);

  }

  function findItem(slug) {
    if (!slug) return null;
    return slugIndex[slug] || null;
  }

  function findBrand(brandSlug) {

    if (!catalog || !brandSlug) return null;

    var brands = getBrands();

    for (var i = 0; i < brands.length; i++) {

      if (brands[i].slug === brandSlug) return brands[i];

    }

    return null;

  }

  function getBrands() {

    if (!catalog) return [];

    if (catalog.brands && catalog.brands.length) return catalog.brands;

    var items = catalog.items || [];

    var m = {};

    var order = [];

    for (var i = 0; i < items.length; i++) {

      var it = items[i];

      var bs = it.brandSlug || "ohne-marke";

      if (!m[bs]) {

        m[bs] = {

          name: it.brand || "Ohne Marke",

          slug: bs,

          thumb: "",

          modelCount: 0

        };

        order.push(bs);

      }

      m[bs].modelCount++;

      if (!m[bs].thumb && it.thumb) m[bs].thumb = it.thumb;

    }

    return order.map(function (k) { return m[k]; });

  }

  function renderError(msg) {

    main.innerHTML =

      '<div class="panel panel--error"><p>' + esc(msg) + "</p></div>";

  }

  function renderLoading() {

    main.innerHTML =

      '<div class="main-loading" role="status" aria-live="polite">' +

      '<p class="main-loading__text">Katalog wird geladen \u2026</p>' +

      '<div class="main-loading__bar"></div>' +

      "</div>";

  }

  function cardImgAlt(brand, label) {

    var parts = [];

    if (brand) parts.push(brand);

    if (label) parts.push(label);

    return parts.length ? parts.join(" — ") + ", Vorschaubild" : "Brille, Vorschaubild";

  }

  function brandVisualSrc(br) {

    if (!br) return "";

    return br.logo || br.thumb || "";

  }

  function renderBrandLogoStrip(brands) {

    var chunks = [];

    for (var i = 0; i < brands.length; i++) {

      var br = brands[i];

      var src = brandVisualSrc(br);

      if (!src) continue;

      chunks.push(

        '<li class="brand-logo-grid__item" role="listitem">' +

        '<a class="brand-logo-grid__link" href="#b/' + encodeURIComponent(br.slug) + '">' +

        '<img class="brand-logo-grid__img" src="' +

        esc(src) +

        '" alt="' +

        esc(br.name) +

        ', Logo" loading="lazy" width="200" height="80">' +

        "</a></li>"

      );

    }

    if (!chunks.length) return "";

    return (

      '<section class="brand-logo-grid" aria-label="Marken im Showroom">' +

      '<ul class="brand-logo-grid__list" role="list">' +

      chunks.join("") +

      "</ul></section>"

    );

  }

  function appendWarnings(html) {

    var warnings = (catalog && catalog.warnings) || [];

    if (!warnings.length) return html;

    html += '<div class="panel panel--warn" role="status"><p>Hinweise beim Import:</p><ul>';

    for (var w = 0; w < warnings.length; w++) {

      html += "<li>" + esc(warnings[w]) + "</li>";

    }

    html += "</ul></div>";

    return html;

  }

  function revealCards(container) {
    if (!container) return;
    var cards = container.querySelectorAll(".card:not([data-revealed])");
    if (!cards.length) return;
    if (!("IntersectionObserver" in window)) {
      for (var f = 0; f < cards.length; f++) cards[f].setAttribute("data-revealed", "");
      return;
    }
    var observer = new IntersectionObserver(function (entries) {
      var batch = [];
      for (var i = 0; i < entries.length; i++) {
        if (entries[i].isIntersecting) {
          batch.push(entries[i].target);
          observer.unobserve(entries[i].target);
        }
      }
      for (var j = 0; j < batch.length; j++) {
        (function (el, delay) {
          setTimeout(function () { el.setAttribute("data-revealed", ""); el.style.animationDelay = delay + "ms"; }, delay);
        })(batch[j], j * 60);
      }
    }, { threshold: 0.05, rootMargin: "0px 0px 80px 0px" });
    for (var c = 0; c < cards.length; c++) observer.observe(cards[c]);
  }

  function bindBrandMarquee() {
    var tracks = document.querySelectorAll(".brands-marquee__track[data-marquee-track]");
    if (!tracks.length) return;

    for (var t = 0; t < tracks.length; t++) {
      (function (track) {
        var container = track.parentElement;
        var list = track.querySelector("[data-marquee-list]");
        if (!container || !list) return;

        var clone = list.cloneNode(true);
        clone.removeAttribute("id");
        clone.setAttribute("aria-hidden", "true");
        track.appendChild(clone);

        var direction = track.getAttribute("data-direction") === "reverse" ? -1 : 1;
        var baseSpeed = 0.5 * direction;
        var speed = baseSpeed;
        var hovering = false;
        var edgeZone = 0.2;
        var halfWidth = track.scrollWidth / 2;
        var offset = direction < 0 ? -halfWidth / 2 : 0;

        container.addEventListener("mouseenter", function () { hovering = true; });
        container.addEventListener("mouseleave", function () {
          hovering = false;
          speed = baseSpeed;
        });

        container.addEventListener("mousemove", function (e) {
          if (!hovering) return;
          var rect = container.getBoundingClientRect();
          var ratio = (e.clientX - rect.left) / rect.width;
          if (ratio < edgeZone) {
            var intensity = 1 - (ratio / edgeZone);
            speed = intensity * 2;
          } else if (ratio > 1 - edgeZone) {
            var intensity = (ratio - (1 - edgeZone)) / edgeZone;
            speed = -(intensity * 2);
          } else {
            speed = 0;
          }
        });

        function tick() {
          offset += speed;
          while (offset <= -halfWidth) offset += halfWidth;
          while (offset >= 0) offset -= halfWidth;
          track.style.transform = "translateX(" + offset + "px)";
          requestAnimationFrame(tick);
        }

        requestAnimationFrame(tick);
      })(tracks[t]);
    }
  }

  function renderBrandList(opts) {

    opts = opts || {};

    var brands = getBrands();

    var n = brands.length;

    var SVG_SEARCH = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><circle cx="11" cy="11" r="8"></circle><line x1="21" y1="21" x2="16.65" y2="16.65"></line></svg>';

    var html = '<div class="list-wrap view-fade">';

    html +=
      '<section class="hero hero--split">' +
      '<div class="hero__text">' +
      '<h1 class="hero__title">Showroom</h1>' +
      '<p class="hero__subtitle">Entdecke sorgf\u00e4ltig ausgew\u00e4hlte Fassungen international bekannter und unabh\u00e4ngiger Designer. Unser Team ber\u00e4t Dich gern vor Ort zu Fassung und Gl\u00e4sern.</p>';

    if (opts.notFoundModel) {

      html +=

        '<div class="panel panel--warn" role="status">' +

        "<p>Dieses Modell ist im Katalog nicht vorhanden. Der Link war ungültig oder veraltet.</p>" +

        "</div>";

    }

    if (opts.notFoundBrand) {

      html +=

        '<div class="panel panel--warn" role="status">' +

        "<p>Dieser Hersteller ist im Katalog nicht vorhanden.</p>" +

        "</div>";

    }

    html = appendWarnings(html);

    html += '</div><div class="hero__brands">';

    if (!n) {

      html +=

        '<div class="list-empty panel" role="status">' +

        "<p class=\"list-empty__p\">Aktuell sind keine Hersteller im Showroom hinterlegt. Bitte versuchen Sie es später erneut oder kontaktieren Sie uns direkt.</p>" +

        '<p class="list-empty__p"><a href="https://www.optikamstauffacher.ch/kontakt/" rel="noopener" target="_blank">Zur Kontaktseite</a></p>' +

        "</div>";

    } else {

      var brandsCardsHtml = "";

      for (var i = 0; i < brands.length; i++) {

        var br = brands[i];

        var thumb = brandVisualSrc(br);

        var mc = br.modelCount || 0;

        var meta = (mc === 1 ? "1 Modell" : mc + " Modelle");

        var displayName = formatBrandName(br.name);

        var imgAlt = esc(displayName) + ", Vorschaubild";

        brandsCardsHtml +=

          '<li class="card card--brand">' +

          '<a class="card__link" href="#brand-' + encodeURIComponent(br.slug) + '" data-scroll-brand="' + esc(br.slug) + '">' +

          '<span class="card__media">' +

          (thumb

            ? '<img src="' + esc(thumb) + '" alt="' + imgAlt + '" loading="lazy" width="400" height="300" sizes="(max-width:479px) 100vw, (max-width:900px) 50vw, 33vw">'

            : '<span class="card__placeholder">Kein Bild</span>') +

          "</span>" +

          '<span class="card__body">' +

          '<span class="card__title card__title--brand">' + esc(displayName) + "</span>" +

          '<span class="card__meta">' + esc(meta) + "</span>" +

          "</span>" +

          "</a>" +

          "</li>";

      }

      html +=
        '<div class="brands-marquee-group">' +
        '<div class="brands-marquee brands-marquee--top">' +
        '<div class="brands-marquee__track" id="brands-marquee-track" data-marquee-track data-direction="forward">' +
        '<ul class="grid grid--brands" id="brand-logos" data-marquee-list role="list">' +
        brandsCardsHtml +
        "</ul>" +
        "</div>" +
        "</div>" +
        '<div class="brands-marquee brands-marquee--bottom">' +
        '<div class="brands-marquee__track" id="brands-marquee-track-bottom" data-marquee-track data-direction="reverse">' +
        '<ul class="grid grid--brands" id="brand-logos-bottom" data-marquee-list role="list" aria-hidden="true">' +
        brandsCardsHtml +
        "</ul>" +
        "</div>" +
        "</div>" +
        "</div>";

    }

    html += '</div></section>';

    html +=
      '<div class="hero__search hero__search--full">' +
      '<div class="search-bar"><div class="search-bar__inner">' +
      '<div class="search-bar__field">' + SVG_SEARCH +
      '<input type="search" class="search-bar__input" id="showroom-search" placeholder="Suche nach Modell, Marke, Material\u2026" autocomplete="off" aria-label="Brillen durchsuchen">' +
      '</div></div>' +
      '<div class="filter-groups" id="filter-groups">';

    html += '<div class="filter-group">' +
      '<span class="filter-group__label">Marke</span>' +
      '<div class="filter-group__chips" data-filter-group="brand">';
    for (var bi = 0; bi < allBrandNames.length; bi++) {
      html += '<button type="button" class="filter-chip" data-filter="brand" data-value="' + esc(allBrandNames[bi]) + '">' + esc(formatBrandName(allBrandNames[bi])) + '</button>';
    }
    html += '</div></div>';

    var katLabels = { "Damen": "Frau", "Herren": "Mann", "Unisex": "Unisex" };
    html += '<div class="filter-group">' +
      '<span class="filter-group__label">Geschlecht</span>' +
      '<div class="filter-group__chips" data-filter-group="kategorie">';
    for (var ki = 0; ki < allKategorien.length; ki++) {
      var katDisplay = katLabels[allKategorien[ki]] || allKategorien[ki];
      html += '<button type="button" class="filter-chip" data-filter="kategorie" data-value="' + esc(allKategorien[ki]) + '">' + esc(katDisplay) + '</button>';
    }
    html += '</div></div>';

    html += '<div class="filter-group">' +
      '<span class="filter-group__label">Typ</span>' +
      '<div class="filter-group__chips" data-filter-group="typ">';
    for (var ti2 = 0; ti2 < allTypen.length; ti2++) {
      html += '<button type="button" class="filter-chip" data-filter="typ" data-value="' + esc(allTypen[ti2]) + '">' + esc(allTypen[ti2]) + '</button>';
    }
    html += '</div></div>';

    html += '<div class="filter-group">' +
      '<span class="filter-group__label">Material</span>' +
      '<div class="filter-group__chips" data-filter-group="material">';
    for (var mti = 0; mti < allMaterials.length; mti++) {
      html += '<button type="button" class="filter-chip" data-filter="material" data-value="' + esc(allMaterials[mti]) + '">' + esc(allMaterials[mti]) + '</button>';
    }
    html += '</div></div>';

    html += '<div class="filter-actions">' +
      '<button type="button" class="filter-reset" id="filter-reset" style="display:none">Filter zur\u00fccksetzen</button>' +
      '<span class="filter-count" id="filter-count"></span>' +
      '</div>';

    html += '</div></div></div>';

    var allItems = (catalog && catalog.items) || [];

    if (allItems.length) {

      var brandGroups = {};
      var brandOrder = [];

      for (var m = 0; m < allItems.length; m++) {
        var groupKey = allItems[m].brandSlug || allItems[m].brand || "andere";
        var groupName = allItems[m].brand || "Andere";
        if (!brandGroups[groupKey]) {
          brandGroups[groupKey] = { name: groupName, items: [] };
          brandOrder.push(groupKey);
        }
        brandGroups[groupKey].items.push(allItems[m]);
      }

      brandOrder.sort(function (a, b) {
        return brandGroups[a].name.localeCompare(brandGroups[b].name);
      });

      for (var gi = 0; gi < brandOrder.length; gi++) {

        var group = brandGroups[brandOrder[gi]];

        var sectionName = formatBrandName(group.name);

        html +=
          '<section class="showroom-models" id="brand-' + esc(brandOrder[gi]) + '" aria-label="' + esc(sectionName) + '">' +
          '<div class="showroom-models__header">' +
          '<h2 class="showroom-models__title">' + esc(sectionName) + '</h2>' +
          '<button type="button" class="btn btn--ghost btn--back-top" data-scroll-top aria-label="Zurück zu allen Herstellern">\u2191 Alle Hersteller</button>' +
          '</div>' +
          '<ul class="grid" role="list">';

        for (var mi = 0; mi < group.items.length; mi++) {

          var it = group.items[mi];

          var mThumb = it.thumb || (it.images && it.images[0]) || "";

          var mLabel = displayModelTitle(it);

          var mBrand = formatBrandName(it.brand || "");

          var mImgAlt = esc(cardImgAlt(mBrand, mLabel));

          html +=

            '<li class="card">' +

            '<a class="card__link" href="#' + encodeURIComponent(it.slug) + '" data-expand-slug="' + esc(it.slug) + '">' +

            '<span class="card__media">' +

            (mThumb

              ? '<img src="' + esc(mThumb) + '" alt="' + mImgAlt + '" loading="lazy" width="400" height="300" sizes="(max-width:479px) 100vw, (max-width:900px) 50vw, 33vw">'

              : '<span class="card__placeholder">Kein Bild</span>') +

            "</span>" +

            '<span class="card__body">' +

            (mBrand ? '<span class="card__brand">' + esc(mBrand) + "</span>" : "") +

            '<span class="card__title">' + esc(mLabel) + "</span>" +

            "</span>" +

            "</a>" +

            wishBtnHTML(it.slug) +

            "</li>";

        }

        html += "</ul></section>";

      }

    }

    html += "</div>";

    main.innerHTML = html;

    bindWishButtons(main);
    bindBrandMarquee();

    var scrollLinks = main.querySelectorAll("[data-scroll-brand]");
    for (var si = 0; si < scrollLinks.length; si++) {
      scrollLinks[si].addEventListener("click", function (e) {
        e.preventDefault();
        var slug = this.getAttribute("data-scroll-brand");
        if (slug) setHashBrand(slug);
      });
    }

    var topBtns = main.querySelectorAll("[data-scroll-top]");
    for (var ti = 0; ti < topBtns.length; ti++) {
      topBtns[ti].addEventListener("click", function () {
        var logos = document.getElementById("brand-logos");
        if (logos) {
          logos.scrollIntoView({ behavior: "smooth", block: "start" });
        } else {
          window.scrollTo({ top: 0, behavior: "smooth" });
        }
      });
    }

    var grids = main.querySelectorAll(".grid");

    for (var g = 0; g < grids.length; g++) {

      bindGridExpand(grids[g]);

    }

    revealCards(main);

    var searchInput = document.getElementById("showroom-search");
    var filterGroups = document.getElementById("filter-groups");
    var filterReset = document.getElementById("filter-reset");
    var filterCountEl = document.getElementById("filter-count");
    var searchResultsContainer = null;

    activeFilters = { brand: [], kategorie: [], typ: [], material: [] };

    function hasActiveFilters() {
      return activeFilters.brand.length || activeFilters.kategorie.length || activeFilters.typ.length || activeFilters.material.length;
    }

    function updateChipStates() {
      if (!filterGroups) return;
      var chips = filterGroups.querySelectorAll(".filter-chip");
      for (var ci = 0; ci < chips.length; ci++) {
        var dim = chips[ci].getAttribute("data-filter");
        var val = chips[ci].getAttribute("data-value");
        var arr = activeFilters[dim] || [];
        var isActive = arr.indexOf(val) !== -1;
        chips[ci].classList.toggle("is-active", isActive);
        chips[ci].setAttribute("aria-pressed", isActive ? "true" : "false");
      }
      if (filterReset) filterReset.style.display = hasActiveFilters() ? "" : "none";
    }

    function runSearch() {
      var q = searchInput ? searchInput.value : "";
      var hasFilters = hasActiveFilters();
      var sections = main.querySelectorAll(".showroom-models");
      var marqueeGroup = main.querySelector(".brands-marquee-group");

      var totalActive = activeFilters.brand.length + activeFilters.kategorie.length + activeFilters.typ.length + activeFilters.material.length;
      if (filterCountEl) {
        filterCountEl.textContent = totalActive ? (totalActive + (totalActive === 1 ? " Filter aktiv" : " Filter aktiv")) : "";
      }

      if (!q && !hasFilters) {
        for (var s = 0; s < sections.length; s++) sections[s].style.display = "";
        if (marqueeGroup) marqueeGroup.style.display = "";
        if (searchResultsContainer) {
          searchResultsContainer.parentNode.removeChild(searchResultsContainer);
          searchResultsContainer = null;
        }
        return;
      }
      for (var h = 0; h < sections.length; h++) sections[h].style.display = "none";
      if (marqueeGroup) marqueeGroup.style.display = "none";
      var results = filterItems(q, activeFilters);
      if (!searchResultsContainer) {
        searchResultsContainer = document.createElement("div");
        searchResultsContainer.className = "search-results";
        var firstSection = main.querySelector(".showroom-models") || main.querySelector(".grid--brands");
        if (firstSection) main.querySelector(".list-wrap").insertBefore(searchResultsContainer, firstSection);
        else main.querySelector(".list-wrap").appendChild(searchResultsContainer);
      }
      var rhtml = '<p class="search-results__count">' + results.length + (results.length === 1 ? " Ergebnis" : " Ergebnisse") + '</p>';
      if (results.length) {
        rhtml += '<ul class="grid" role="list">';
        for (var ri = 0; ri < results.length; ri++) {
          var it = results[ri];
          var mThumb = it.thumb || (it.images && it.images[0]) || "";
          var mLabel = displayModelTitle(it);
          var mBrand = formatBrandName(it.brand || "");
          var mImgAlt = esc(cardImgAlt(mBrand, mLabel));
          rhtml +=
            '<li class="card">' +
            '<a class="card__link" href="#' + encodeURIComponent(it.slug) + '" data-expand-slug="' + esc(it.slug) + '">' +
            '<span class="card__media">' +
            (mThumb ? '<img src="' + esc(mThumb) + '" alt="' + mImgAlt + '" loading="lazy" width="400" height="300" sizes="(max-width:479px) 100vw, (max-width:900px) 50vw, 33vw">' : '<span class="card__placeholder">Kein Bild</span>') +
            '</span>' +
            '<span class="card__body">' +
            (mBrand ? '<span class="card__brand">' + esc(mBrand) + '</span>' : '') +
            '<span class="card__title">' + esc(mLabel) + '</span>' +
            '</span></a>' +
            wishBtnHTML(it.slug) + '</li>';
        }
        rhtml += '</ul>';
      } else {
        rhtml += '<p class="search-results__empty">Keine Brillen f\u00fcr diese Filterauswahl gefunden.</p>';
      }
      searchResultsContainer.innerHTML = rhtml;
      bindWishButtons(searchResultsContainer);
      var sg = searchResultsContainer.querySelector(".grid");
      if (sg) bindGridExpand(sg);
      revealCards(searchResultsContainer);
    }

    if (filterGroups) {
      filterGroups.addEventListener("click", function (e) {
        var chip = e.target.closest(".filter-chip");
        if (!chip) return;
        var dim = chip.getAttribute("data-filter");
        var val = chip.getAttribute("data-value");
        if (!dim || !val || !activeFilters[dim]) return;
        var idx = activeFilters[dim].indexOf(val);
        if (idx === -1) { activeFilters[dim].push(val); } else { activeFilters[dim].splice(idx, 1); }
        updateChipStates();
        runSearch();
      });
    }

    if (filterReset) {
      filterReset.addEventListener("click", function () {
        activeFilters = { brand: [], kategorie: [], typ: [], material: [] };
        updateChipStates();
        runSearch();
      });
    }

    if (searchInput) {
      var debounceTimer = null;
      searchInput.addEventListener("input", function () {
        clearTimeout(debounceTimer);
        debounceTimer = setTimeout(runSearch, 200);
      });
    }

    requestAnimationFrame(function () {

      main.focus();

    });

  }

  function renderModelList(brand, opts) {

    opts = opts || {};

    var items = (catalog && catalog.items) || [];

    var warnings = (catalog && catalog.warnings) || [];

    var filtered = [];

    for (var i = 0; i < items.length; i++) {

      if (items[i].brandSlug === brand.slug) filtered.push(items[i]);

    }

    var n = filtered.length;

    var brandDisplayName = formatBrandName(brand.name);

    var html = '<div class="list-wrap view-fade">';

    html +=

      '<nav class="list-nav">' +

      '<button type="button" class="btn btn--ghost" data-all-brands>\u2190 Alle Hersteller</button>' +

      "</nav>";

    html +=

      '<header class="list-intro">' +

      '<h1 class="list-intro__title">' + esc(brandDisplayName) + "</h1>";

    var brandLogo = brandVisualSrc(brand);

    if (brandLogo) {

      html +=

        '<div class="brand-logo-strip brand-logo-strip--single">' +

        '<img class="brand-logo-strip__img brand-logo-strip__img--hero" src="' +

        esc(brandLogo) +

        '" alt="' +

        esc(brandDisplayName) +

        ', Logo" loading="lazy" width="280" height="112">' +

        "</div>";

    }

    html +=

      '<p class="list-intro__p">Modelle von ' + esc(brandDisplayName) + " im \u00dcberblick.</p>" +

      '<p class="list-intro__meta">' +

      (n === 1 ? "1 Modell" : n + " Modelle") +

      "</p>" +

      "</header>";

    if (opts.notFound) {

      html +=

        '<div class="panel panel--warn" role="status">' +

        "<p>Dieses Modell ist im Katalog nicht vorhanden. Der Link war ungültig oder veraltet.</p>" +

        "</div>";

    }

    if (warnings.length) {

      html += '<div class="panel panel--warn" role="status"><p>Hinweise beim Import:</p><ul>';

      for (var w = 0; w < warnings.length; w++) {

        html += "<li>" + esc(warnings[w]) + "</li>";

      }

      html += "</ul></div>";

    }

    if (!n) {

      html +=

        '<div class="list-empty panel" role="status">' +

        "<p class=\"list-empty__p\">Für diesen Hersteller sind keine Modelle hinterlegt.</p>" +

        "</div>";

    } else {

      html += '<ul class="grid" role="list">';

      for (var j = 0; j < filtered.length; j++) {

        var it = filtered[j];

        var thumb = it.thumb || (it.images && it.images[0]) || "";

        var label = displayModelTitle(it);

        var brandName = formatBrandName(it.brand || "");

        var imgAlt = esc(cardImgAlt(brandName, label));

        html +=

          '<li class="card">' +

          '<a class="card__link" href="#' + encodeURIComponent(it.slug) + '" data-expand-slug="' + esc(it.slug) + '">' +

          '<span class="card__media">' +

          (thumb

            ? '<img src="' + esc(thumb) + '" alt="' + imgAlt + '" loading="lazy" width="400" height="300" sizes="(max-width:479px) 100vw, (max-width:900px) 50vw, 33vw">'

            : '<span class="card__placeholder">Kein Bild</span>') +

          "</span>" +

          '<span class="card__body">' +

          (brandName ? '<span class="card__brand">' + esc(brandName) + "</span>" : "") +

          '<span class="card__title">' + esc(label) + "</span>" +

          "</span>" +

          "</a>" +

          wishBtnHTML(it.slug) +

          "</li>";

      }

      html += "</ul>";

    }

    html += "</div>";

    main.innerHTML = html;

    bindWishButtons(main);

    var allBrands = main.querySelector("[data-all-brands]");

    if (allBrands) {

      allBrands.addEventListener("click", function () {

        clearHash();

        render();

      });

    }

    var grids = main.querySelectorAll(".grid");

    for (var g = 0; g < grids.length; g++) {

      bindGridExpand(grids[g]);

    }

    revealCards(main);

    requestAnimationFrame(function () {

      main.focus();

    });

  }

  function rebuildGallery(galleryRoot, newImgs, titleLabel, imageLabels) {
    if (!galleryRoot || !newImgs.length) return;

    var state = galleryRoot._galleryState;
    if (state) {
      if (galleryRoot._stopAutoplay) galleryRoot._stopAutoplay();
      state.imgs = newImgs;
      state.labels = imageLabels || [];
      state.titleLabel = titleLabel || "";
      state.idx = 0;
    }

    var mainImg = galleryRoot.querySelector("[data-main-img]");
    if (mainImg) {
      mainImg.src = newImgs[0];
      if (titleLabel) mainImg.alt = titleLabel;
    }
    var thumbsUl = galleryRoot.querySelector(".gallery__thumbs");
    if (thumbsUl) {
      var html = "";
      for (var t = 0; t < newImgs.length; t++) {
        var isSun = newImgs[t].toLowerCase().indexOf("sun") !== -1;
        var tn = t + 1;
        var lbl = (imageLabels && imageLabels[t]) || "";
        var alt = lbl ? lbl + " (" + tn + "/" + newImgs.length + ")" : "Bild " + tn + " von " + newImgs.length;
        html += '<li data-img-type="' + (isSun ? "sun" : "opt") + '">' +
          '<button type="button" class="thumb' + (t === 0 ? " is-active" : "") +
          '" data-index="' + t + '">' +
          '<img src="' + esc(newImgs[t]) + '" alt="' + esc(alt) +
          '" loading="lazy" width="96" height="72"></button></li>';
      }
      thumbsUl.innerHTML = html;
    }
    var arrows = galleryRoot.querySelectorAll("[data-prev], [data-next]");
    for (var a = 0; a < arrows.length; a++) {
      arrows[a].style.display = newImgs.length > 1 ? "" : "none";
    }
    galleryRoot.setAttribute("data-index", "0");

    if (state && galleryRoot._startAutoplay) {
      galleryRoot._startAutoplay();
    } else if (!state) {
      bindGallery(galleryRoot, newImgs, titleLabel, imageLabels);
    }
  }

  function classifyImages(imgs) {
    var sun = [], opt = [];
    for (var i = 0; i < imgs.length; i++) {
      var lower = imgs[i].toLowerCase();
      var fname = lower.split("/").pop();
      if (fname.indexOf("sun") !== -1 || lower.indexOf("-sun/") !== -1 || lower.indexOf("-sun\\") !== -1 || lower.indexOf("/dick-moby-s-") !== -1) {
        sun.push(imgs[i]);
      } else {
        opt.push(imgs[i]);
      }
    }
    return { sun: sun, opt: opt };
  }

  function renderDetail(item) {

    var imgs = item.images || [];

    var paragraphs = item.paragraphs || [];

    var title = displayModelTitle(item);

    var brand = formatBrandName(item.brand || "");

    var brandSlug = item.brandSlug || "";

    var meta = getItemMeta(item);
    var hasBothTypes = meta.typ === "Sonne und Korrektur";
    var classified = classifyImages(imgs);
    var activeImgs = imgs;

    var html =

      '<article class="detail view-fade">' +

      '<nav class="detail__nav">' +

      '<button type="button" class="btn btn--ghost" data-back>' + (brandSlug ? '\u2190 Zur\u00fcck zu den Modellen' : '\u2190 Zur\u00fcck zum Showroom') + '</button>' +

      "</nav>" +

      '<div class="detail__grid">';

    if (hasBothTypes && classified.sun.length && classified.opt.length) {
      html +=
        '<div class="gallery-type-toggle" data-type-toggle>' +
        '<button type="button" class="gallery-type-toggle__btn is-active" data-toggle-type="all">Alle</button>' +
        '<button type="button" class="gallery-type-toggle__btn" data-toggle-type="opt">Korrektur</button>' +
        '<button type="button" class="gallery-type-toggle__btn" data-toggle-type="sun">Sonne</button>' +
        '</div>';
    }

    if (imgs.length) {

      html +=

        '<div class="detail__gallery" tabindex="0" role="region" aria-label="Produktbilder" data-gallery data-index="0">' +

        '<div class="gallery__main gallery__main--carousel">' +

        '<img src="' +

        esc(imgs[0]) +

        '" alt="' +

        esc(title) +

        '" class="gallery__hero" data-main-img width="800" height="600" sizes="(max-width:900px) 100vw, 50vw">' +

        (imgs.length > 1 ?

          '<button type="button" class="gallery__arrow gallery__arrow--prev" data-prev aria-label="Vorheriges Bild">' + SVG_PREV + '</button>' +

          '<button type="button" class="gallery__arrow gallery__arrow--next" data-next aria-label="N\u00e4chstes Bild">' + SVG_NEXT + '</button>'

        : '') +

        (imgs.length > 1 ? '<div class="gallery__thumbs-wrap gallery__thumbs-wrap--overlay"><ul class="gallery__thumbs" role="list">' : '');

      if (imgs.length > 1) {

        for (var t = 0; t < imgs.length; t++) {

          var tn = t + 1;

          var iLabel = (item.imageLabels && item.imageLabels[t]) || "";

          var thumbAlt = iLabel ? iLabel + " (" + tn + "/" + imgs.length + ")" : "Bild " + tn + " von " + imgs.length;

          var isSunImg = classified.sun.indexOf(imgs[t]) !== -1;

          html +=

            '<li data-img-type="' + (isSunImg ? "sun" : "opt") + '"><button type="button" class="thumb' +

            (t === 0 ? " is-active" : "") +

            '" data-index="' +

            t +

            '">' +

            '<img src="' +

            esc(imgs[t]) +

            '" alt="' +

            esc(thumbAlt) +

            '" loading="lazy" width="96" height="72">' +

            "</button></li>";

        }

        html += '</ul></div>';

      }

      html += "</div></div>";

    } else {

      html +=

        '<div class="detail__gallery detail__gallery--empty">' +

        '<p class="gallery__empty">Keine Bilder vorhanden.</p>' +

        "</div>";

    }

    var effLabelsDetail = getEffectiveLabels(item);

    html +=

      '<div class="detail__text">' +

      (brand ? '<p class="detail__brand">' + esc(brand) + "</p>" : "") +

      '<h1 class="detail__title" tabindex="-1">' +

      esc(title) +

      "</h1>" +

      metaBadgesHTML(item) +

      wishBtnDetailHTML(item.slug) +
      shareBtnHTML(item.slug) +

      '<p class="detail__color" data-color-label>' + esc(effLabelsDetail[0] || "") + '</p>';

    for (var p = 0; p < paragraphs.length; p++) {

      html += "<p class=\"detail__p\">" + esc(paragraphs[p]).replace(/\n/g, "<br>") + "</p>";

    }

    html += "</div></div></article>";

    main.innerHTML = html;

    bindWishButtons(main);

    var back = main.querySelector("[data-back]");

    if (back) {

      back.addEventListener("click", function () {

        if (brandSlug) {

          setHashBrand(brandSlug);

        } else {

          clearHash();

          render();

        }

      });

    }

    if (imgs.length) {

      var galleryEl = main.querySelector("[data-gallery]");
      bindGallery(galleryEl, imgs, title, effLabelsDetail);

      var toggleWrap = main.querySelector("[data-type-toggle]");
      if (toggleWrap && galleryEl) {
        var toggleBtns = toggleWrap.querySelectorAll("[data-toggle-type]");
        for (var tb = 0; tb < toggleBtns.length; tb++) {
          toggleBtns[tb].addEventListener("click", (function (galleryRoot, allImgs, classifiedImgs, titleLbl, labels) {
            return function () {
              var mode = this.getAttribute("data-toggle-type");
              var siblings = this.parentNode.querySelectorAll("[data-toggle-type]");
              for (var s = 0; s < siblings.length; s++) siblings[s].classList.remove("is-active");
              this.classList.add("is-active");
              var filtered;
              if (mode === "sun") filtered = classifiedImgs.sun;
              else if (mode === "opt") filtered = classifiedImgs.opt;
              else filtered = allImgs;
              rebuildGallery(galleryRoot, filtered, titleLbl, labels);
            };
          })(galleryEl, imgs, classified, title, effLabelsDetail));
        }
      }

    }

    requestAnimationFrame(function () {

      var h1 = main.querySelector(".detail__title");

      if (h1) h1.focus();

    });

  }

  function bindGallery(rootEl, imgs, titleLabel, imageLabels) {

    if (!rootEl || !imgs.length) return;

    var mainImg = rootEl.querySelector("[data-main-img]");

    var colorLabel = rootEl.parentNode ? rootEl.parentNode.querySelector("[data-color-label]") : null;

    var state = { imgs: imgs, labels: imageLabels || [], titleLabel: titleLabel || "", idx: 0 };

    rootEl._galleryState = state;

    function setIndex(n) {

      var curImgs = state.imgs;
      if (!curImgs.length) return;
      state.idx = ((n % curImgs.length) + curImgs.length) % curImgs.length;

      rootEl.setAttribute("data-index", String(state.idx));

      if (mainImg) {

        mainImg.classList.add("gallery__hero--fading");

        var snapIdx = state.idx;
        setTimeout(function () {

          mainImg.src = state.imgs[snapIdx];

          if (state.titleLabel) mainImg.alt = state.titleLabel;

          mainImg.classList.remove("gallery__hero--fading");

        }, 120);

      }

      if (colorLabel) {

        colorLabel.textContent = state.labels[state.idx] || "";

      }

      var curThumbs = rootEl.querySelectorAll(".thumb");
      for (var i = 0; i < curThumbs.length; i++) {

        curThumbs[i].classList.toggle("is-active", i === state.idx);

      }

      scrollActiveThumb(state.idx);

    }

    var prev = rootEl.querySelector("[data-prev]");

    var next = rootEl.querySelector("[data-next]");

    if (prev) prev.addEventListener("click", function () { setIndex(state.idx - 1); resetAutoplay(); });

    if (next) next.addEventListener("click", function () { setIndex(state.idx + 1); resetAutoplay(); });

    rootEl.addEventListener("click", function (e) {
      var thumbBtn = e.target.closest(".thumb");
      if (!thumbBtn) return;
      var ix = parseInt(thumbBtn.getAttribute("data-index"), 10);
      if (!isNaN(ix)) setIndex(ix);
      resetAutoplay();
    });

    rootEl.addEventListener("keydown", function (e) {

      if (e.key !== "ArrowLeft" && e.key !== "ArrowRight") return;

      e.preventDefault();

      if (e.key === "ArrowLeft") setIndex(state.idx - 1);

      else setIndex(state.idx + 1);

      resetAutoplay();

    });

    var touchStartX = null;

    rootEl.addEventListener(

      "touchstart",

      function (e) {

        if (!e.changedTouches || !e.changedTouches.length) return;

        touchStartX = e.changedTouches[0].clientX;

      },

      { passive: true }

    );

    rootEl.addEventListener(

      "touchend",

      function (e) {

        if (touchStartX == null || !e.changedTouches || !e.changedTouches.length) return;

        var dx = e.changedTouches[0].clientX - touchStartX;

        touchStartX = null;

        if (Math.abs(dx) < 48) return;

        if (dx < 0) setIndex(state.idx + 1);

        else setIndex(state.idx - 1);

        resetAutoplay();

      },

      { passive: true }

    );

    var thumbsWrap = rootEl.querySelector(".gallery__thumbs-wrap");
    var thumbsList = rootEl.querySelector(".gallery__thumbs");

    function scrollActiveThumb(activeIdx) {
      var curThumbs = rootEl.querySelectorAll(".thumb");
      if (!thumbsList || !curThumbs[activeIdx]) return;
      var li = curThumbs[activeIdx].closest("li") || curThumbs[activeIdx];
      if (thumbsList.scrollWidth <= thumbsList.clientWidth) return;
      var offset = li.offsetLeft - thumbsList.offsetLeft - (thumbsList.clientWidth / 2) + (li.offsetWidth / 2);
      thumbsList.scrollTo({ left: Math.max(0, offset), behavior: "smooth" });
    }

    function updateThumbsFade() {
      if (!thumbsWrap || !thumbsList) return;
      var hasOverflow = thumbsList.scrollWidth > thumbsList.clientWidth + 2;
      var atEnd = thumbsList.scrollLeft + thumbsList.clientWidth >= thumbsList.scrollWidth - 2;
      thumbsWrap.classList.toggle("has-overflow", hasOverflow && !atEnd);
    }

    if (thumbsList) {
      thumbsList.addEventListener("scroll", updateThumbsFade, { passive: true });
      setTimeout(updateThumbsFade, 200);
    }

    var autoInterval = null;
    var AUTOPLAY_DELAY = 3500;

    function startAutoplay() {
      stopAutoplay();
      if (state.imgs.length <= 1) return;
      autoInterval = setInterval(function () {
        setIndex(state.idx + 1);
      }, AUTOPLAY_DELAY);
    }

    function stopAutoplay() {
      if (autoInterval) { clearInterval(autoInterval); autoInterval = null; }
    }

    function resetAutoplay() {
      startAutoplay();
    }

    startAutoplay();
    rootEl._stopAutoplay = stopAutoplay;
    rootEl._startAutoplay = startAutoplay;

  }

  var expandEscapeHandler = null;

  function closeInlineDetail() {
    var existing = document.querySelector(".card-expand");
    if (existing) {
      var gallery = existing.querySelector("[data-gallery]");
      if (gallery && gallery._stopAutoplay) gallery._stopAutoplay();
      existing.classList.remove("card-expand--open");
      var parent = existing.parentNode;
      setTimeout(function () {
        if (existing.parentNode) existing.parentNode.removeChild(existing);
      }, 500);
    }
    var active = document.querySelectorAll(".card--active");
    for (var i = 0; i < active.length; i++) {
      active[i].classList.remove("card--active");
      var link = active[i].querySelector("[data-expand-slug]");
      if (link) link.setAttribute("aria-expanded", "false");
    }
    if (expandEscapeHandler) {
      document.removeEventListener("keydown", expandEscapeHandler);
      expandEscapeHandler = null;
    }
  }

  function buildExpandHTML(item) {
    var imgs = item.images || [];
    var paragraphs = item.paragraphs || [];
    var title = displayModelTitle(item);
    var brand = formatBrandName(item.brand || "");
    var meta = getItemMeta(item);
    var hasBothTypes = meta.typ === "Sonne und Korrektur";
    var classified = classifyImages(imgs);

    var html =
      '<div class="card-expand__wrap">' +
      '<div class="card-expand__inner">' +
      '<button type="button" class="card-expand__close" aria-label="Schliessen">\u00d7</button>' +
      '<div class="card-expand__grid">';

    if (hasBothTypes && classified.sun.length && classified.opt.length) {
      html +=
        '<div class="gallery-type-toggle" data-type-toggle>' +
        '<button type="button" class="gallery-type-toggle__btn is-active" data-toggle-type="all">Alle</button>' +
        '<button type="button" class="gallery-type-toggle__btn" data-toggle-type="opt">Korrektur</button>' +
        '<button type="button" class="gallery-type-toggle__btn" data-toggle-type="sun">Sonne</button>' +
        '</div>';
    }

    if (imgs.length) {
      html +=
        '<div class="card-expand__gallery" tabindex="0" role="region" aria-label="Produktbilder" data-gallery data-index="0">' +
        '<div class="gallery__main gallery__main--carousel">' +
        '<img src="' + esc(imgs[0]) + '" alt="' + esc(title) + '" class="gallery__hero" data-main-img width="800" height="600" sizes="(max-width:900px) 100vw, 50vw">' +
        (imgs.length > 1 ?
          '<button type="button" class="gallery__arrow gallery__arrow--prev" data-prev aria-label="Vorheriges Bild">' + SVG_PREV + '</button>' +
          '<button type="button" class="gallery__arrow gallery__arrow--next" data-next aria-label="N\u00e4chstes Bild">' + SVG_NEXT + '</button>'
        : '') +
        (imgs.length > 1 ? '<div class="gallery__thumbs-wrap gallery__thumbs-wrap--overlay"><ul class="gallery__thumbs" role="list">' : '');
      if (imgs.length > 1) {
        for (var t = 0; t < imgs.length; t++) {
          var eLabel = (item.imageLabels && item.imageLabels[t]) || "";
          var thumbAlt = eLabel ? eLabel + " (" + (t+1) + "/" + imgs.length + ")" : "Bild " + (t + 1) + " von " + imgs.length;
          var isSunImg = classified.sun.indexOf(imgs[t]) !== -1;
          html +=
            '<li data-img-type="' + (isSunImg ? "sun" : "opt") + '"><button type="button" class="thumb' +
            (t === 0 ? " is-active" : "") +
            '" data-index="' + t + '">' +
            '<img src="' + esc(imgs[t]) + '" alt="' + esc(thumbAlt) + '" loading="lazy" width="96" height="72">' +
            '</button></li>';
        }
        html += '</ul></div>';
      }
      html += '</div></div>';
    } else {
      html +=
        '<div class="card-expand__gallery card-expand__gallery--empty">' +
        '<p>Keine Bilder vorhanden.</p></div>';
    }

    var effLabels = getEffectiveLabels(item);

    html +=
      '<div class="card-expand__text">' +
      (brand ? '<p class="card-expand__brand">' + esc(brand) + '</p>' : '') +
      '<h2 class="card-expand__title" tabindex="-1">' + esc(title) + '</h2>' +
      metaBadgesHTML(item) +
      '<div class="card-expand__actions">' +
      wishBtnDetailHTML(item.slug) +
      shareBtnHTML(item.slug) +
      '</div>' +
      '<p class="detail__color" data-color-label>' + esc(effLabels[0] || "") + '</p>';

    var descParts = [];
    var dataParts = [];
    for (var p = 0; p < paragraphs.length; p++) {
      var para = paragraphs[p];
      if (/^(Material|Grösse|Farben|Oberfläche|Preis|Herstellung|Nachhaltigkeit|Features|Form|EK-Preis|Kategorie|Farben \(Details\)):/.test(para)) {
        dataParts.push(para);
      } else {
        descParts.push(para);
      }
    }

    for (var d = 0; d < descParts.length; d++) {
      html += '<p class="card-expand__desc">' + esc(descParts[d]).replace(/\n/g, "<br>") + '</p>';
    }

    if (dataParts.length) {
      var pinned = [];
      var rest = [];
      for (var s = 0; s < dataParts.length; s++) {
        var colonIdx = dataParts[s].indexOf(":");
        var label = dataParts[s].substring(0, colonIdx).trim();
        if (label === "Farben" || label === "Farben (Details)") {
          continue;
        }
        if (label === "Preis") {
          pinned.push(dataParts[s]);
        } else {
          rest.push(dataParts[s]);
        }
      }
      var sorted = pinned.concat(rest);
      html += '<div class="card-expand__specs">';
      for (var s2 = 0; s2 < sorted.length; s2++) {
        var cIdx = sorted[s2].indexOf(":");
        var lbl = sorted[s2].substring(0, cIdx).trim();
        var val = sorted[s2].substring(cIdx + 1).trim();
        if (lbl === "Preis") {
          html += '<div class="card-expand__spec card-expand__spec--static"><dt class="card-expand__spec-label card-expand__spec-label--static">' + esc(lbl) + '</dt><dd class="card-expand__spec-value">' + esc(val) + '</dd></div>';
        } else {
          html += '<details class="card-expand__spec"><summary class="card-expand__spec-label">' + esc(lbl) + '</summary><div class="card-expand__spec-value">' + esc(val) + '</div></details>';
        }
      }
      html += '</div>';
    }

    html += '</div></div></div></div>';
    return html;
  }

  function getRowEndSibling(cardLi) {
    var grid = cardLi.parentNode;
    if (!grid) return null;
    var cards = [];
    for (var c = grid.firstElementChild; c; c = c.nextElementSibling) {
      if (c.classList.contains("card")) cards.push(c);
    }
    var clickedTop = cardLi.getBoundingClientRect().top;
    var lastInRow = cardLi;
    var idx = cards.indexOf(cardLi);
    for (var i = idx + 1; i < cards.length; i++) {
      if (Math.abs(cards[i].getBoundingClientRect().top - clickedTop) < 4) {
        lastInRow = cards[i];
      } else {
        break;
      }
    }
    return lastInRow.nextElementSibling;
  }

  function openInlineDetail(slug, cardLi) {
    var item = findItem(slug);
    if (!item) return;

    var currentExpand = document.querySelector(".card-expand");
    var currentSlug = currentExpand ? currentExpand.getAttribute("data-slug") : null;

    closeInlineDetail();

    if (currentSlug === slug) return;

    var li = document.createElement("li");
    li.className = "card-expand";
    li.setAttribute("data-slug", slug);
    li.innerHTML = buildExpandHTML(item);

    cardLi.classList.add("card--active");
    var expandLink = cardLi.querySelector("[data-expand-slug]");
    if (expandLink) expandLink.setAttribute("aria-expanded", "true");

    var insertBefore = getRowEndSibling(cardLi);
    if (insertBefore) {
      cardLi.parentNode.insertBefore(li, insertBefore);
    } else {
      cardLi.parentNode.appendChild(li);
    }

    var imgs = item.images || [];
    var expandGalleryEl = li.querySelector("[data-gallery]");
    if (imgs.length && expandGalleryEl) {
      var expandTitle = displayModelTitle(item);
      var expandLabels = getEffectiveLabels(item);
      bindGallery(expandGalleryEl, imgs, expandTitle, expandLabels);

      var expandToggle = li.querySelector("[data-type-toggle]");
      if (expandToggle) {
        var expandClassified = classifyImages(imgs);
        var expandBtns = expandToggle.querySelectorAll("[data-toggle-type]");
        for (var eb = 0; eb < expandBtns.length; eb++) {
          expandBtns[eb].addEventListener("click", (function (gRoot, allI, clI, tLbl, iLbl) {
            return function () {
              var mode = this.getAttribute("data-toggle-type");
              var sibs = this.parentNode.querySelectorAll("[data-toggle-type]");
              for (var s = 0; s < sibs.length; s++) sibs[s].classList.remove("is-active");
              this.classList.add("is-active");
              var filtered;
              if (mode === "sun") filtered = clI.sun;
              else if (mode === "opt") filtered = clI.opt;
              else filtered = allI;
              rebuildGallery(gRoot, filtered, tLbl, iLbl);
            };
          })(expandGalleryEl, imgs, expandClassified, expandTitle, expandLabels));
        }
      }
    }

    bindWishButtons(li);

    var closeBtn = li.querySelector(".card-expand__close");
    if (closeBtn) {
      closeBtn.addEventListener("click", function () {
        closeInlineDetail();
      });
    }

    expandEscapeHandler = function (e) {
      if (e.key === "Escape") closeInlineDetail();
    };
    document.addEventListener("keydown", expandEscapeHandler);

    requestAnimationFrame(function () {
      requestAnimationFrame(function () {
        li.classList.add("card-expand--open");
        setTimeout(function () {
          li.scrollIntoView({ behavior: "smooth", block: "start" });
        }, 350);
        var heading = li.querySelector(".card-expand__title");
        if (heading) heading.focus();
      });
    });
  }

  function bindGridExpand(gridEl) {
    if (!gridEl) return;
    gridEl.addEventListener("click", function (e) {
      var link = e.target.closest("[data-expand-slug]");
      if (!link) return;
      e.preventDefault();
      var slug = link.getAttribute("data-expand-slug");
      var cardLi = link.closest(".card");
      if (slug && cardLi) openInlineDetail(slug, cardLi);
    });
  }

  function buildSearchIndex() {
    var items = (catalog && catalog.items) || [];
    slugIndex = {};
    searchableItems = [];
    var formSet = {};
    var matSet = {};
    var katSet = {};
    var typSet = {};
    var brandSet = {};
    for (var i = 0; i < items.length; i++) {
      var it = items[i];
      slugIndex[it.slug] = it;
      var form = "";
      var material = "";
      var kategorie = "";
      var typ = "";
      var paras = it.paragraphs || [];
      for (var p = 0; p < paras.length; p++) {
        var low = paras[p].toLowerCase();
        if (!form && low.indexOf("form:") === 0) form = paras[p].substring(5).trim();
        if (!material && low.indexOf("material:") === 0) material = paras[p].substring(9).trim();
        if (!kategorie && low.indexOf("kategorie:") === 0) kategorie = paras[p].substring(10).trim();
        if (!typ && low.indexOf("typ:") === 0) typ = paras[p].substring(4).trim();
      }
      var typArr;
      if (typ) {
        typArr = [typ.trim()];
      } else {
        typArr = ["Korrektur"];
      }
      var searchText = [it.title, it.brand, form, material, kategorie, typ, it.skuPrefix || "",
        (it.imageLabels || []).join(" ")].join(" ").toLowerCase();
      searchableItems.push({ item: it, searchText: searchText, form: form, material: material, kategorie: kategorie, typen: typArr });
      if (form) {
        var fs = form.split(",");
        for (var fi = 0; fi < fs.length; fi++) {
          var fv = fs[fi].trim();
          if (fv && !formSet[fv]) formSet[fv] = true;
        }
      }
      if (material && !matSet[material]) matSet[material] = true;
      if (kategorie && !katSet[kategorie]) katSet[kategorie] = true;
      for (var tvi = 0; tvi < typArr.length; tvi++) {
        if (!typSet[typArr[tvi]]) typSet[typArr[tvi]] = true;
      }
      if (it.brand && !brandSet[it.brand]) brandSet[it.brand] = true;
    }
    allForms = Object.keys(formSet).sort();
    allMaterials = Object.keys(matSet).sort();
    allKategorien = Object.keys(katSet).sort();
    allTypen = ["Korrektur", "Sonne", "Sonne und Korrektur"];
    allBrandNames = Object.keys(brandSet).sort(function (a, b) {
      return formatBrandName(a).localeCompare(formatBrandName(b));
    });
  }

  function filterItems(query, filters) {
    var q = (query || "").toLowerCase().trim();
    var f = filters || {};
    var brandArr = f.brand || [];
    var katArr = f.kategorie || [];
    var typArr = f.typ || [];
    var matArr = f.material || [];
    var results = [];
    for (var i = 0; i < searchableItems.length; i++) {
      var si = searchableItems[i];
      if (q && si.searchText.indexOf(q) === -1) continue;
      if (brandArr.length && brandArr.indexOf(si.item.brand) === -1) continue;
      if (katArr.length) {
        var katMatch = false;
        for (var k = 0; k < katArr.length; k++) {
          if (si.kategorie.toLowerCase() === katArr[k].toLowerCase()) { katMatch = true; break; }
        }
        if (!katMatch) continue;
      }
      if (typArr.length) {
        var typMatch = false;
        for (var t = 0; t < typArr.length; t++) {
          for (var t2 = 0; t2 < si.typen.length; t2++) {
            var siTyp = si.typen[t2].toLowerCase();
            var filterTyp = typArr[t].toLowerCase();
            if (siTyp === filterTyp) { typMatch = true; break; }
            if (siTyp === "sonne und korrektur" && (filterTyp === "sonne" || filterTyp === "korrektur")) { typMatch = true; break; }
          }
          if (typMatch) break;
        }
        if (!typMatch) continue;
      }
      if (matArr.length) {
        var matMatch = false;
        for (var m = 0; m < matArr.length; m++) {
          if (si.material.toLowerCase() === matArr[m].toLowerCase()) { matMatch = true; break; }
        }
        if (!matMatch) continue;
      }
      results.push(si.item);
    }
    return results;
  }

  function handleImgError(e) {
    var img = e.target;
    if (img.tagName !== "IMG" || img.dataset.fallback) return;
    img.dataset.fallback = "1";
    img.style.display = "none";
    var placeholder = document.createElement("span");
    placeholder.className = "card__placeholder card__placeholder--broken";
    placeholder.textContent = "Bild nicht verfügbar";
    if (img.parentNode) img.parentNode.appendChild(placeholder);
  }
  document.addEventListener("error", handleImgError, true);

  function copyToClipboard(text) {
    if (navigator.clipboard && navigator.clipboard.writeText) {
      navigator.clipboard.writeText(text);
      return true;
    }
    var ta = document.createElement("textarea");
    ta.value = text;
    ta.style.position = "fixed";
    ta.style.left = "-9999px";
    document.body.appendChild(ta);
    ta.select();
    try { document.execCommand("copy"); } catch (e) { /* ignore */ }
    document.body.removeChild(ta);
    return true;
  }

  function shareBtnHTML(slug) {
    var url = window.location.origin + window.location.pathname + "#" + encodeURIComponent(slug);
    return '<button type="button" class="btn btn--share" data-share="' + esc(url) + '" aria-label="Link teilen">' +
      '<svg width="13" height="13" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 12v8a2 2 0 0 0 2 2h12a2 2 0 0 0 2-2v-8"/><polyline points="16 6 12 2 8 6"/><line x1="12" y1="2" x2="12" y2="15"/></svg>' +
      ' Link teilen</button>';
  }

  function render() {

    var route = parseHashRoute();

    var baseTitle = "Brillen-Showroom | Optik am Stauffacher";

    var isPageChange = prevRouteView !== route.view;
    prevRouteView = route.view;
    if (isPageChange) {
      var prefersReduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
      window.scrollTo({ top: 0, behavior: prefersReduced ? "auto" : "smooth" });
    }

    if (route.view === "brands") {

      document.title = baseTitle;

      renderBrandList({ notFoundModel: false, notFoundBrand: false });

      return;

    }

    if (route.view === "models") {

      var brand = findBrand(route.brandSlug);

      if (!brand) {

        clearHash();

        document.title = baseTitle;

        renderBrandList({ notFoundBrand: true });

        return;

      }

      document.title = formatBrandName(brand.name) + " | " + baseTitle;

      renderModelList(brand, {});

      return;

    }

    if (route.view === "detail" && route.slug) {

      var item = findItem(route.slug);

      if (item) {

        renderDetail(item);

        document.title = displayModelTitle(item) + " | " + baseTitle;

        return;

      }

      clearHash();

      document.title = baseTitle;

      renderBrandList({ notFoundModel: true });

      return;

    }

    document.title = baseTitle;

    renderBrandList();

  }

  document.addEventListener("click", function (e) {
    var shareBtn = e.target.closest("[data-share]");
    if (!shareBtn) return;
    e.preventDefault();
    var url = shareBtn.getAttribute("data-share");
    if (navigator.share) {
      navigator.share({ title: document.title, url: url }).catch(function () {});
    } else {
      copyToClipboard(url);
      var orig = shareBtn.innerHTML;
      shareBtn.innerHTML = '\u2713 Link kopiert!';
      shareBtn.classList.add("btn--share-copied");
      setTimeout(function () { shareBtn.innerHTML = orig; shareBtn.classList.remove("btn--share-copied"); }, 2000);
    }
  });

  (function initDarkToggle() {
    var DARK_KEY = "oas-dark";
    var saved = localStorage.getItem(DARK_KEY);
    if (saved === "1") document.documentElement.classList.add("dark");
    document.addEventListener("click", function (e) {
      var btn = e.target.closest("[data-dark-toggle]");
      if (!btn) return;
      var isDark = document.documentElement.classList.toggle("dark");
      localStorage.setItem(DARK_KEY, isDark ? "1" : "0");
      btn.textContent = isDark ? "\u2600" : "\u263E";
    });
    var dtBtn = document.querySelector("[data-dark-toggle]");
    if (dtBtn) dtBtn.textContent = document.documentElement.classList.contains("dark") ? "\u2600" : "\u263E";
  })();

  function initWishlistHeader() {
    var toggleBtn = document.querySelector("[data-wishlist-toggle]");
    if (toggleBtn) {
      toggleBtn.addEventListener("click", function () { toggleSidebar(); });
    }
    createWishlistSidebar();
    updateWishlistUI();
  }

  function load() {

    renderLoading();

    initWishlistHeader();

    fetch("catalog.json", { credentials: "same-origin" })

      .then(function (r) {

        if (!r.ok) throw new Error("catalog.json konnte nicht geladen werden (" + r.status + ").");

        return r.json();

      })

      .then(function (data) {

        catalog = data;
        buildSearchIndex();

        render();

      })

      .catch(function (err) {

        renderError(

          err.message ||

            "Daten konnten nicht geladen werden. Bitte über einen Webserver öffnen (nicht file://)."

        );

      });

  }

  window.addEventListener("hashchange", render);

  load();

})();

(function initOasHeader() {

  var burger = document.querySelector("[data-oas-burger]");

  var overlay = document.querySelector("[data-oas-overlay]");

  if (!burger || !overlay) return;

  function setOpen(open) {

    overlay.classList.toggle("is-open", open);

    burger.classList.toggle("is-open", open);

    overlay.setAttribute("aria-hidden", open ? "false" : "true");

    burger.setAttribute("aria-expanded", open ? "true" : "false");

    burger.setAttribute("aria-label", open ? "Menü schliessen" : "Menü öffnen");

    document.body.classList.toggle("oas-nav-open", open);

  }

  function isWide() {

    return window.matchMedia("(min-width: 1025px)").matches;

  }

  burger.addEventListener("click", function () {

    setOpen(!overlay.classList.contains("is-open"));

  });

  overlay.querySelectorAll("a").forEach(function (a) {

    a.addEventListener("click", function () {

      setOpen(false);

    });

  });

  document.addEventListener("keydown", function (e) {

    if (e.key === "Escape" && overlay.classList.contains("is-open")) {

      setOpen(false);

    }

  });

  window.addEventListener("resize", function () {

    if (isWide()) setOpen(false);

  });

  var header = document.querySelector("[data-oas-header]");
  if (header) {
    var ticking = false;
    window.addEventListener("scroll", function () {
      if (!ticking) {
        requestAnimationFrame(function () {
          header.classList.toggle("oas-header--compact", window.scrollY > 60);
          ticking = false;
        });
        ticking = true;
      }
    }, { passive: true });
  }

})();
