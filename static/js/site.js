(() => {
  "use strict";

  /* Mobile navigation */
  const toggle = document.querySelector(".nav-toggle");
  const nav = document.getElementById("primary-nav");
  if (toggle && nav) {
    const closeNav = (returnFocus = false) => {
      nav.classList.remove("is-open");
      toggle.setAttribute("aria-expanded", "false");
      toggle.setAttribute("aria-label", "打开导航菜单");
      if (returnFocus) toggle.focus();
    };
    const openNav = () => {
      nav.classList.add("is-open");
      toggle.setAttribute("aria-expanded", "true");
      toggle.setAttribute("aria-label", "关闭导航菜单");
    };
    toggle.addEventListener("click", () => {
      if (nav.classList.contains("is-open")) closeNav();
      else openNav();
    });
    nav.addEventListener("click", (event) => {
      if (event.target.closest("a")) closeNav();
    });
    document.addEventListener("click", (event) => {
      if (!nav.classList.contains("is-open")) return;
      if (event.target.closest(".site-header")) return;
      closeNav();
    });
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && nav.classList.contains("is-open")) {
        closeNav(true);
      }
    });
    window.addEventListener("resize", () => {
      if (window.innerWidth > 760 && nav.classList.contains("is-open")) closeNav();
    });
  }

  /* Media gallery category filter + client-side pagination */
  const galleries = Array.from(document.querySelectorAll("[data-media-grid]"));
  const filterButtons = Array.from(document.querySelectorAll("[data-filter]"));
  const scrollBehavior = window.matchMedia("(prefers-reduced-motion: reduce)").matches ? "auto" : "smooth";

  galleries.forEach((grid) => {
    const cards = Array.from(grid.querySelectorAll(".media-card"));
    if (!cards.length) return;

    const pageSize = Math.max(1, Number.parseInt(grid.dataset.pageSize || "12", 10) || 12);
    const pager = grid.parentElement.querySelector("[data-pagination]");
    const empty = grid.parentElement.querySelector("[data-empty]");
    let activeFilter = "all";
    let currentPage = 1;

    const getFiltered = () =>
      activeFilter === "all"
        ? cards
        : cards.filter((card) => card.dataset.category === activeFilter);

    const pageItems = (totalPages) => {
      if (totalPages <= 7) {
        return Array.from({ length: totalPages }, (_, index) => index + 1);
      }
      const pages = new Set([1, totalPages, currentPage, currentPage - 1, currentPage + 1]);
      if (currentPage <= 3) [2, 3, 4].forEach((page) => pages.add(page));
      if (currentPage >= totalPages - 2) {
        [totalPages - 3, totalPages - 2, totalPages - 1].forEach((page) => pages.add(page));
      }
      const sorted = Array.from(pages)
        .filter((page) => page >= 1 && page <= totalPages)
        .sort((a, b) => a - b);
      const items = [];
      sorted.forEach((page, index) => {
        if (index && page - sorted[index - 1] > 1) items.push("ellipsis");
        items.push(page);
      });
      return items;
    };

    const makeButton = (label, page, options = {}) => {
      const button = document.createElement("button");
      button.type = "button";
      button.textContent = label;
      if (options.ariaLabel) button.setAttribute("aria-label", options.ariaLabel);
      if (options.disabled) button.disabled = true;
      if (options.current) button.setAttribute("aria-current", "page");
      if (page != null && !options.disabled && !options.current) {
        button.addEventListener("click", () => {
          if (page === currentPage) return;
          currentPage = page;
          render();
          const anchor = grid.parentElement.querySelector(".filter-bar") || grid;
          anchor.scrollIntoView({ behavior: scrollBehavior, block: "start" });
        });
      }
      return button;
    };

    const renderPager = (totalPages, totalItems) => {
      if (!pager) return;
      pager.replaceChildren();
      if (totalPages <= 1) {
        pager.hidden = true;
        return;
      }
      pager.hidden = false;
      pager.appendChild(
        makeButton("上一页", currentPage - 1, {
          ariaLabel: "上一页",
          disabled: currentPage === 1,
        }),
      );
      pageItems(totalPages).forEach((item) => {
        if (item === "ellipsis") {
          const ellipsis = document.createElement("span");
          ellipsis.className = "pagination-ellipsis";
          ellipsis.textContent = "…";
          ellipsis.setAttribute("aria-hidden", "true");
          pager.appendChild(ellipsis);
          return;
        }
        pager.appendChild(
          makeButton(String(item), item, {
            ariaLabel: `第 ${item} 页`,
            current: item === currentPage,
          }),
        );
      });
      pager.appendChild(
        makeButton("下一页", currentPage + 1, {
          ariaLabel: "下一页",
          disabled: currentPage === totalPages,
        }),
      );
      const status = document.createElement("span");
      status.className = "pagination-status";
      status.setAttribute("aria-live", "polite");
      status.textContent = `第 ${currentPage} / ${totalPages} 页 · 共 ${totalItems} 项`;
      pager.appendChild(status);
    };

    const render = () => {
      const filtered = getFiltered();
      const totalPages = Math.max(1, Math.ceil(filtered.length / pageSize));
      currentPage = Math.min(Math.max(1, currentPage), totalPages);
      const start = (currentPage - 1) * pageSize;
      const visible = new Set(filtered.slice(start, start + pageSize));
      cards.forEach((card) => {
        const show = visible.has(card);
        card.hidden = !show;
        if (!show) return;
        card.querySelectorAll("img").forEach((img) => {
          if (img.loading === "lazy") {
            img.loading = "eager";
            if (!img.complete && !img.currentSrc) {
              const src = img.getAttribute("src");
              if (src) img.setAttribute("src", src);
            }
          }
        });
      });
      if (empty) empty.hidden = filtered.length !== 0;
      renderPager(totalPages, filtered.length);
    };

    const applyFilter = (filter) => {
      activeFilter = filter || "all";
      currentPage = 1;
      filterButtons.forEach((button) => {
        const active = button.dataset.filter === activeFilter;
        button.classList.toggle("is-active", active);
        button.setAttribute("aria-pressed", active ? "true" : "false");
      });
      render();
    };

    filterButtons.forEach((button) => {
      button.addEventListener("click", () => applyFilter(button.dataset.filter || "all"));
    });

    render();
  });
})();