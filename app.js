(() => {
  "use strict";
  const $ = (s, root = document) => root.querySelector(s);
  const $$ = (s, root = document) => [...root.querySelectorAll(s)];
  const content = $(".content");
  if (!content) return;

  const homeMarkup = content.innerHTML;
  const labels = {
    home: "خانه", explore: "کشف ویدئوها", classes: "کلاس‌های من",
    live: "کلاس‌های زنده", people: "افراد و مدرس‌ها",
    wallet: "کیف پول", profile: "پروفایل من"
  };
  let currentView = "home";
  let searchTerm = "";

  const toast = (message) => {
    const el = $("#toast");
    if (!el) return;
    el.textContent = message;
    el.classList.add("show");
    clearTimeout(window.__hamkelasToast);
    window.__hamkelasToast = setTimeout(() => el.classList.remove("show"), 2800);
  };
  const info = (title, message) => {
    $("#infoTitle").textContent = title;
    $("#infoText").textContent = message;
    $("#infoDialog").showModal();
  };
  const escapeHTML = (value) => String(value).replace(/[&<>"']/g, ch => ({
    "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;"
  })[ch]);

  const page = (title, subtitle, body) => `
    <div class="welcome-row">
      <div><div class="eyebrow"><span class="spark">✦</span> فضای رشد و یادگیری تو</div>
      <h1>${title}</h1><p class="muted">${subtitle}</p></div>
      <button class="primary-btn" data-action="home">⌂ بازگشت به خانه</button>
    </div>
    ${body}
    <footer>© ۲۰۲۶ هم‌کلاس · نسخه اولیه نمایشی <span>ساخته‌شده برای یادگیری بهتر</span></footer>`;

  const emptyCard = (icon, title, desc, action, label) => `
    <article class="stat-card" style="display:block;padding:20px">
      <span class="stat-icon purple">${icon}</span><h3 style="font-size:14px;margin:12px 0 6px">${title}</h3>
      <p class="muted" style="line-height:2">${desc}</p>
      <button class="outline-btn" data-action="${action}" style="margin-top:12px">${label}</button>
    </article>`;

  const views = {
    explore: () => page("کشف ویدئوها", "ویدئوها و موضوعات مورد علاقه‌ات را پیدا کن", `
      <div class="section-heading"><div><h2>جست‌وجوی محتوا</h2><p>عنوان ویدئو یا موضوع را بنویس</p></div></div>
      <input id="contentSearch" type="search" value="${escapeHTML(searchTerm)}" placeholder="مثلاً آموزش ریاضی، برنامه‌نویسی..." style="width:100%;padding:13px;border:1px solid #e8e9f0;border-radius:12px;background:white;margin-bottom:16px">
      <div class="category-grid">
        ${["آموزش و درس","کسب‌وکار","فناوری","هنر و خلاقیت","زبان"].map((x,i)=>`<button class="category-card" data-filter="${x}"><span class="cat-icon cat-violet">${["▤","▥","⌘","✧","文"][i]}</span><b>${x}</b><small>نمایش محتوای این موضوع</small></button>`).join("")}
      </div>
      <div class="section-heading"><div><h2 id="exploreResultTitle">محتوای پیشنهادی</h2><p>نمونه‌های نمایشی تا زمان اتصال سامانه انتشار</p></div></div>
      <div class="video-grid">
        <article class="video-card"><div class="video-thumb thumb-one"><span class="play">▶</span><span class="thumb-label">آموزش</span></div><div class="video-info"><span class="avatar avatar-sm avatar-purple">م</span><div><b>چطور بهتر و عمیق‌تر یاد بگیریم؟</b><small>مدرس هم‌کلاس · نمونه نمایشی</small></div><button class="dots" data-action="video">•••</button></div></article>
        <article class="video-card"><div class="video-thumb thumb-two"><span class="play">▶</span><span class="thumb-label">فناوری</span></div><div class="video-info"><span class="avatar avatar-sm avatar-blue">ر</span><div><b>شروع برنامه‌نویسی از صفر</b><small>آکادمی نمونه · نمونه نمایشی</small></div><button class="dots" data-action="video">•••</button></div></article>
        <article class="video-card"><div class="video-thumb thumb-three"><span class="play">▶</span><span class="thumb-label">مهارت</span></div><div class="video-info"><span class="avatar avatar-sm avatar-orange">آ</span><div><b>مدیریت زمان برای روزهای شلوغ</b><small>آموزش‌یار · نمونه نمایشی</small></div><button class="dots" data-action="video">•••</button></div></article>
      </div>`),
    classes: () => page("کلاس‌های من", "دوره‌ها و کلاس‌هایی که در آن‌ها شرکت می‌کنی", `
      <div class="stats-grid">${emptyCard("▣","هنوز کلاسی نداری","بعد از ثبت‌نام در یک دوره، کلاس‌هایت اینجا نمایش داده می‌شوند.","explore","کشف دوره‌ها")}</div>
      <div class="bottom-banner"><div><span class="banner-icon">✦</span><div><b>مدرس هستی؟</b><p>می‌توانی در نسخه‌های بعدی دوره آموزشی خودت را بسازی.</p></div></div><button class="outline-btn" data-action="create">ایجاد محتوا</button></div>`),
    live: () => page("کلاس‌های زنده", "اتاق‌های آموزشی زنده", `
      <div class="bottom-banner"><div><span class="banner-icon">◉</span><div><b>هنوز کلاس زنده‌ای در دسترس نیست</b><p>اتصال صوت و تصویر و ساخت اتاق زنده به راه‌اندازی سرور و سرویس رسانه نیاز دارد.</p></div></div><button class="outline-btn" data-action="create-live">ساخت کلاس</button></div>`),
    people: () => page("افراد و مدرس‌ها", "جامعه یادگیرنده‌ها و آموزگارها", `
      <div class="stats-grid">${emptyCard("♧","فهرست مدرس‌ها","با فعال شدن حساب‌های واقعی، مدرس‌ها و پروفایل عمومی آن‌ها اینجا نمایش داده می‌شود.","login","ساخت حساب نمایشی")}</div>`),
    wallet: () => page("کیف پول", "مدیریت اعتبار و تراکنش‌ها", `
      <div class="stats-grid">${emptyCard("▤","موجودی نمایشی","۰ تومان · پرداخت و برداشت واقعی هنوز فعال نیست و به درگاه امن و سرور نیاز دارد.","about","اطلاعات بیشتر")}</div>`),
    profile: () => page("پروفایل من", "اطلاعات حساب نمایشی تو", `
      <div class="stats-grid">
        <article class="stat-card" style="grid-column:1/-1;display:flex;gap:16px;align-items:center;padding:22px">
          <span class="avatar avatar-purple" style="width:58px;height:58px;font-size:22px">س</span>
          <div><strong id="profileName" style="font-size:17px">سینا دورقی</strong><small style="display:block">حساب شخصی · نسخه نمایشی</small></div>
        </article>
        ${emptyCard("✎","ویرایش اطلاعات","نام نمایشی را می‌توانی با فرم ورود/ثبت‌نام تغییر بدهی.","login","ویرایش نام نمایشی")}
      </div>`)
  };

  function setView(view, updateHash = true) {
    if (!labels[view]) view = "home";
    currentView = view;
    $$(".nav-item").forEach(btn => {
      const active = btn.dataset.view === view;
      btn.classList.toggle("active", active);
      if (active) btn.setAttribute("aria-current", "page");
      else btn.removeAttribute("aria-current");
    });
    $("#pageTitle").textContent = labels[view];
    content.innerHTML = view === "home" ? homeMarkup : views[view]();
    $("#sidebar").classList.remove("open");
    if (updateHash && location.hash !== "#" + view) history.replaceState(null, "", "#" + view);
    if (view === "explore") {
      const search = $("#contentSearch");
      if (search) search.addEventListener("input", () => {
        searchTerm = search.value;
        $("#exploreResultTitle").textContent = searchTerm ? "نتایج جست‌وجو برای: " + searchTerm : "محتوای پیشنهادی";
      });
    }
  }

  function openAuth() { $("#authDialog").showModal(); }
  function handleAction(action) {
    switch (action) {
      case "home": setView("home"); break;
      case "explore": setView("explore"); break;
      case "live": case "create-live": setView("live"); break;
      case "login": openAuth(); break;
      case "create": info("ایجاد محتوای جدید", "در این مرحله فقط ظاهر و مسیر این بخش آماده شده است. بارگذاری و انتشار واقعی ویدئو پس از ساخت سرور و فضای ذخیره‌سازی فعال می‌شود."); break;
      case "search": setView("explore"); setTimeout(() => $("#contentSearch")?.focus(), 0); break;
      case "notifications": info("اعلان‌ها", "فعلاً اعلان جدیدی نداری. اعلان‌های واقعی پس از راه‌اندازی حساب و سرور اضافه می‌شوند."); break;
      case "about": info("هم‌کلاس چیست؟", "فضایی برای آموزش، کلاس زنده، ویدئو و ارتباط بین یادگیرنده‌ها و مدرس‌ها. این نسخه، نمونه اولیه رابط کاربری است."); break;
      case "video": info("ویدئوی نمایشی", "پخش ویدئو در این نسخه هنوز به فایل ویدئویی واقعی متصل نشده است."); break;
      default: break;
    }
  }

  document.addEventListener("click", event => {
    const nav = event.target.closest("[data-view]");
    if (nav) { event.preventDefault(); setView(nav.dataset.view); return; }
    const action = event.target.closest("[data-action]");
    if (action) { event.preventDefault(); handleAction(action.dataset.action); return; }
    const category = event.target.closest("[data-category], [data-filter]");
    if (category) {
      const value = category.dataset.category || category.dataset.filter;
      searchTerm = value;
      setView("explore");
      const search = $("#contentSearch");
      if (search) { search.value = value; $("#exploreResultTitle").textContent = "محتوای موضوع «" + value + "»"; }
      return;
    }
    if (event.target.closest(".play")) info("پخش ویدئو", "این ویدئو در حال حاضر تصویر نمایشی دارد و فایل پخش واقعی هنوز اضافه نشده است.");
  });

  $("#menuBtn")?.addEventListener("click", () => $("#sidebar").classList.toggle("open"));
  $("#authForm")?.addEventListener("submit", event => {
    event.preventDefault();
    const name = $("#displayName").value.trim();
    const type = $("#accountType").selectedOptions[0].textContent;
    if (!name) { toast("لطفاً نام نمایشی را وارد کن."); return; }
    localStorage.setItem("hamkelas_demo_name", name);
    localStorage.setItem("hamkelas_demo_type", type);
    $("#welcomeTitle") && ($("#welcomeTitle").textContent = "سلام " + name + "، خوش اومدی 👋");
    $(".user-mini b") && ($(".user-mini b").textContent = name);
    $(".user-mini small") && ($(".user-mini small").textContent = type);
    $("#authDialog").close();
    toast("پروفایل نمایشی ذخیره شد؛ هنوز حساب واقعی سروری نیست.");
  });

  const savedName = localStorage.getItem("hamkelas_demo_name");
  const savedType = localStorage.getItem("hamkelas_demo_type");
  if (savedName) {
    $("#welcomeTitle").textContent = "سلام " + savedName + "، خوش اومدی 👋";
    $(".user-mini b").textContent = savedName;
    $(".user-mini small").textContent = savedType || "حساب شخصی";
  }

  // Always start at Home; an old profile hash or cached route must not trap the user there.
  const initial = location.hash.slice(1);
  setView(initial === "home" || !labels[initial] ? "home" : initial, false);
  if (initial !== "home") history.replaceState(null, "", location.pathname + location.search + "#home");

  if ("serviceWorker" in navigator && location.protocol.startsWith("http")) {
    window.addEventListener("load", () => navigator.serviceWorker.register("./sw.js").catch(() => {}));
  }
})();