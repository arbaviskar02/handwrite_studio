(() => {
  const FONT_FAMILIES = {
    neat: '"Patrick Hand", cursive',
    casual: '"Caveat", cursive',
    cursive: '"Dancing Script", cursive',
    fast_notes: '"Indie Flower", cursive',
    custom: '"Patrick Hand", cursive',
  };

  const INK_COLORS = {
    blue_ballpoint: { hex: "#1a388a", alpha: 0.9 },
    dark_gel: { hex: "#16181e", alpha: 0.96 },
    fountain_blue: { hex: "#12427e", alpha: 0.86 },
    pencil_graphite: { hex: "#484c52", alpha: 0.78 },
  };

  const HL_COLORS = {
    yellow: "rgba(255, 232, 58, 0.42)",
    pink: "rgba(255, 118, 174, 0.36)",
    none: null,
  };

  const state = {
    mode: "input",
    ink: "blue_ballpoint",
    highlighter: "yellow",
    shell: "bash",
  };

  const els = {
    sourcePath: document.getElementById("cfg-source-path"),
    sourcePathLabel: document.getElementById("source-path-label"),
    pathGroup: document.getElementById("path-group"),
    output: document.getElementById("cfg-output"),
    font: document.getElementById("cfg-font"),
    customFontGroup: document.getElementById("custom-font-group"),
    customFont: document.getElementById("cfg-custom-font"),
    paper: document.getElementById("cfg-paper"),
    seed: document.getElementById("cfg-seed"),
    title: document.getElementById("cfg-title"),
    date: document.getElementById("cfg-date"),
    pageNumbers: document.getElementById("cfg-page-numbers"),
    redHeadings: document.getElementById("cfg-red-headings"),
    scanEffect: document.getElementById("cfg-scan-effect"),
    offline: document.getElementById("cfg-offline"),
    calibration: document.getElementById("cfg-calibration"),
    markdown: document.getElementById("cfg-markdown"),
    cmdText: document.getElementById("cli-command-text"),
    copyBtn: document.getElementById("copy-cmd-btn"),
    canvas: document.getElementById("live-preview-canvas"),
    canvasFrame: document.getElementById("canvas-frame"),
    lightbox: document.getElementById("lightbox"),
    lightboxImg: document.getElementById("lightbox-img"),
    lightboxCap: document.getElementById("lightbox-caption"),
    lightboxClose: document.getElementById("lightbox-close"),
  };

  function mulberry32(seed) {
    let a = seed >>> 0;
    return function () {
      a |= 0;
      a = (a + 0x6d2b79f5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }

  function quoteArg(val, shell) {
    if (!val) return '""';
    if (!/[\s"'$`]/.test(val)) return val;
    if (shell === "powershell") {
      return `'${val.replace(/'/g, "''")}'`;
    }
    return `"${val.replace(/(["\\$`])/g, "\\$1")}"`;
  }

  function buildCommand() {
    const parts = [state.shell === "powershell" ? "python handwrite_studio.py" : "python3 handwrite_studio.py"];
    const out = els.output.value.trim();

    if (els.calibration.checked) {
      parts.push("--print-calibration");
      if (out) parts.push(`--output ${quoteArg(out, state.shell)}`);
      return parts.join(" ");
    }

    if (state.mode === "input") {
      const src = els.sourcePath.value.trim() || "notes.md";
      parts.push(`--input ${quoteArg(src, state.shell)}`);
    } else if (state.mode === "clipboard") {
      parts.push("--clipboard");
    } else {
      const folder = els.sourcePath.value.trim() || "./inbox";
      parts.push(`--watch ${quoteArg(folder, state.shell)}`);
    }

    if (out) parts.push(`--output ${quoteArg(out, state.shell)}`);

    if (els.font.value === "custom") {
      const cf = els.customFont.value.trim() || "fonts/custom.ttf";
      parts.push(`--custom-font ${quoteArg(cf, state.shell)}`);
    } else if (els.font.value !== "neat") {
      parts.push(`--font ${els.font.value}`);
    }

    if (state.ink !== "blue_ballpoint") parts.push(`--ink ${state.ink}`);
    if (state.highlighter !== "yellow") parts.push(`--highlighter ${state.highlighter}`);
    if (els.paper.value !== "ruled") parts.push(`--paper ${els.paper.value}`);
    if (els.title.value.trim()) parts.push(`--title ${quoteArg(els.title.value.trim(), state.shell)}`);
    if (els.date.value.trim()) parts.push(`--date ${quoteArg(els.date.value.trim(), state.shell)}`);
    if (els.pageNumbers.checked) parts.push("--page-numbers");
    if (els.redHeadings.checked) parts.push("--red-headings");
    if (els.scanEffect.checked) parts.push("--scan-effect");
    if (els.offline.checked) parts.push("--offline");
    if (els.seed.value !== "") parts.push(`--seed ${parseInt(els.seed.value, 10)}`);

    if (parts.length <= 4) return parts.join(" ");
    const cont = state.shell === "powershell" ? " `\n  " : " \\\n  ";
    return parts[0] + cont + parts.slice(1).join(cont);
  }

  function parseInlineSegments(text) {
    const segs = [];
    let i = 0;
    while (i < text.length) {
      if (text.startsWith("==", i)) {
        const end = text.indexOf("==", i + 2);
        if (end !== -1) {
          segs.push({ text: text.slice(i + 2, end), hl: true, code: false });
          i = end + 2;
          continue;
        }
      }
      if (text[i] === "`") {
        const end = text.indexOf("`", i + 1);
        if (end !== -1) {
          segs.push({ text: text.slice(i + 1, end), hl: false, code: true });
          i = end + 1;
          continue;
        }
      }
      let next = text.length;
      const nh = text.indexOf("==", i);
      const nc = text.indexOf("`", i);
      if (nh !== -1 && nh < next) next = nh;
      if (nc !== -1 && nc < next) next = nc;
      segs.push({ text: text.slice(i, next), hl: false, code: false });
      i = next;
    }
    return segs;
  }

  function drawWobblyLine(ctx, x0, y0, x1, y1, rng, amp = 0.8) {
    const steps = Math.max(4, Math.floor(Math.hypot(x1 - x0, y1 - y0) / 24));
    ctx.beginPath();
    ctx.moveTo(x0, y0);
    for (let s = 1; s <= steps; s++) {
      const t = s / steps;
      const env = Math.sin(t * Math.PI);
      const j = (rng() - 0.5) * 2 * amp * env;
      ctx.lineTo(x0 + (x1 - x0) * t, y0 + (y1 - y0) * t + j);
    }
    ctx.stroke();
  }

  function drawCalibrationSheet(ctx, w, h) {
    ctx.fillStyle = "#ffffff";
    ctx.fillRect(0, 0, w, h);
    ctx.strokeStyle = "#1c1f26";
    ctx.lineWidth = 1.5;
    const pad = w * (10 / 210);
    ctx.strokeRect(pad, pad, w - pad * 2, h - pad * 2);

    ctx.fillStyle = "#1c1f26";
    ctx.font = 'bold 13px "JetBrains Mono", monospace';
    ctx.fillText("HANDWRITE STUDIO — A4 PRINT CALIBRATION", w * 0.13, h * 0.068);
    ctx.fillStyle = "#5c626e";
    ctx.font = '9px "JetBrains Mono", monospace';
    ctx.fillText("Print at 100% Actual Size. Disable Fit-to-Page.", w * 0.13, h * 0.085);

    const mmToPx = w / 210;
    ctx.strokeStyle = "#1c4ea8";
    ctx.lineWidth = 0.8;
    for (let y = 34; y <= 246; y += 8) {
      const py = y * mmToPx;
      ctx.beginPath();
      ctx.moveTo(24 * mmToPx, py);
      ctx.lineTo(194 * mmToPx, py);
      ctx.stroke();
      ctx.fillStyle = "#1c4ea8";
      ctx.font = '7px "JetBrains Mono", monospace';
      ctx.fillText(`${y}mm`, 29 * mmToPx, py - 2);
    }

    ctx.fillStyle = "#b02a36";
    ctx.fillRect(55 * mmToPx, 225 * mmToPx, 100 * mmToPx, 4);
    ctx.font = 'bold 8px "JetBrains Mono", monospace';
    ctx.fillText("EXACT 100.0 mm CHECK BAR", 58 * mmToPx, 223 * mmToPx);
  }

  function renderPreviewCanvas() {
    const canvas = els.canvas;
    const ctx = canvas.getContext("2d");
    const w = canvas.width;
    const h = canvas.height;
    const seedNum = els.seed.value !== "" ? parseInt(els.seed.value, 10) || 42 : 1234;
    const rng = mulberry32(seedNum);

    els.canvasFrame.classList.toggle("scan-active", els.scanEffect.checked);

    if (els.calibration.checked) {
      drawCalibrationSheet(ctx, w, h);
      return;
    }

    const paper = els.paper.value;
    ctx.fillStyle = paper === "plain" || paper === "margin_only" ? "#ffffff" : "#fcfbf7";
    ctx.fillRect(0, 0, w, h);

    const mm = w / 210;
    const headerY = 24 * mm;
    const firstLineY = 34 * mm;
    const lineH = 8 * mm;
    const marginX = 24 * mm;
    const leftX = 28 * mm;
    const rightX = w - 16 * mm;

    if (paper === "ruled") {
      ctx.strokeStyle = "#c4d6e8";
      ctx.lineWidth = 1;
      for (let y = firstLineY; y < h - 16 * mm; y += lineH) {
        ctx.beginPath();
        ctx.moveTo(0, y);
        ctx.lineTo(w, y);
        ctx.stroke();
      }
      ctx.strokeStyle = "#e098a2";
      ctx.lineWidth = 1.4;
      ctx.beginPath();
      ctx.moveTo(0, headerY);
      ctx.lineTo(w, headerY);
      ctx.moveTo(0, headerY + 3);
      ctx.lineTo(w, headerY + 3);
      ctx.moveTo(marginX, 0);
      ctx.lineTo(marginX, h);
      ctx.stroke();
    } else if (paper === "margin_only") {
      ctx.strokeStyle = "#e098a2";
      ctx.lineWidth = 1.3;
      ctx.beginPath();
      ctx.moveTo(marginX, 0);
      ctx.lineTo(marginX, h);
      ctx.moveTo(0, headerY);
      ctx.lineTo(w, headerY);
      ctx.stroke();
    } else if (paper === "grid") {
      for (let i = 0, x = 10 * mm; x < w - 10 * mm; i++, x += 5 * mm) {
        ctx.strokeStyle = i % 5 === 0 ? "#bacee0" : "#dae5ec";
        ctx.lineWidth = i % 5 === 0 ? 1 : 0.6;
        ctx.beginPath();
        ctx.moveTo(x, 10 * mm);
        ctx.lineTo(x, h - 10 * mm);
        ctx.stroke();
      }
      for (let i = 0, y = 10 * mm; y < h - 10 * mm; i++, y += 5 * mm) {
        ctx.strokeStyle = i % 5 === 0 ? "#bacee0" : "#dae5ec";
        ctx.lineWidth = i % 5 === 0 ? 1 : 0.6;
        ctx.beginPath();
        ctx.moveTo(10 * mm, y);
        ctx.lineTo(w - 10 * mm, y);
        ctx.stroke();
      }
    } else if (paper === "dotted") {
      ctx.fillStyle = "#bcc2ca";
      for (let y = 12 * mm; y < h - 12 * mm; y += 5 * mm) {
        for (let x = 12 * mm; x < w - 12 * mm; x += 5 * mm) {
          ctx.beginPath();
          ctx.arc(x, y, 0.9, 0, Math.PI * 2);
          ctx.fill();
        }
      }
    }

    const ink = INK_COLORS[state.ink];
    const hlColor = HL_COLORS[state.highlighter];
    const handFont = FONT_FAMILIES[els.font.value];
    const baseSize = els.font.value === "casual" ? 25 : 21;

    function drawGlyphText(text, x, y, fontStr, colorHex, baseAlpha = ink.alpha) {
      let cx = x;
      ctx.font = fontStr;
      for (let i = 0; i < text.length; i++) {
        const ch = text[i];
        const adv = ctx.measureText(ch).width;
        if (ch === " ") {
          cx += adv * (0.85 + rng() * 0.35);
          continue;
        }
        const dy = (rng() - 0.5) * 2.2;
        const rot = ((rng() - 0.5) * 2.4 * Math.PI) / 180;
        ctx.save();
        ctx.translate(cx + adv / 2, y + dy);
        ctx.rotate(rot);
        ctx.fillStyle = colorHex;
        ctx.globalAlpha = Math.max(0.55, Math.min(1, baseAlpha + (rng() - 0.5) * 0.14));
        ctx.fillText(ch, -adv / 2, 0);
        ctx.restore();
        cx += adv + (rng() - 0.5) * 0.4;
      }
      return cx;
    }

    // Header metadata
    const titleVal = els.title.value.trim();
    if (titleVal) {
      const col = els.redHeadings.checked ? "#a8222c" : ink.hex;
      drawGlyphText(titleVal, leftX, headerY - 8, `bold ${baseSize + 2}px ${handFont}`, col);
    }
    const dateVal = els.date.value.trim();
    if (dateVal) {
      const reserve = els.pageNumbers.checked ? 72 : 8;
      ctx.font = `15px ${handFont}`;
      const dw = ctx.measureText(`Date: ${dateVal}`).width;
      drawGlyphText(`Date: ${dateVal}`, rightX - reserve - dw, headerY - 9, `15px ${handFont}`, ink.hex, 0.8);
    }
    if (els.pageNumbers.checked) {
      ctx.strokeStyle = ink.hex;
      ctx.lineWidth = 1.2;
      ctx.strokeRect(rightX - 58, headerY - 28, 56, 22);
      drawGlyphText("Pg 1/1", rightX - 49, headerY - 12, `14px ${handFont}`, ink.hex);
    }

    // Body lines from scratchpad
    const rawLines = els.markdown.value.split("\n");
    let y = firstLineY;
    let inCode = false;
    let lineIdx = 0;

    for (const raw of rawLines) {
      if (y > h - 22 * mm) break;
      const trimmed = raw.trim();
      if (trimmed.startsWith("```")) {
        inCode = !inCode;
        y += lineH * 0.25;
        continue;
      }
      const waveX = Math.sin(lineIdx * 0.5) * 2.2;
      lineIdx++;

      if (inCode) {
        const bx = leftX + 12;
        const bw = rightX - bx - 10;
        ctx.fillStyle = "rgba(232, 236, 244, 0.65)";
        ctx.fillRect(bx, y - lineH * 0.68, bw, lineH);
        ctx.save();
        ctx.setLineDash([7, 5]);
        ctx.strokeStyle = "#3a4a66";
        ctx.lineWidth = 1;
        ctx.strokeRect(bx, y - lineH * 0.68, bw, lineH);
        ctx.restore();
        drawGlyphText(raw, bx + 12, y - 2, '14px "Courier Prime", monospace', "#222a3a", 0.92);
        y += lineH;
        continue;
      }

      if (!trimmed) {
        y += lineH * 0.5;
        continue;
      }

      if (trimmed.startsWith("# ")) {
        const col = els.redHeadings.checked ? "#a8222c" : ink.hex;
        const endX = drawGlyphText(trimmed.slice(2), leftX + waveX, y, `bold ${baseSize + 8}px ${handFont}`, col);
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.4;
        drawWobblyLine(ctx, leftX, y + 4, endX + 4, y + 4, rng);
        drawWobblyLine(ctx, leftX + 2, y + 7.5, endX - 2, y + 7.5, rng);
        y += lineH * 1.45;
        continue;
      }

      let x = leftX + waveX;
      let content = trimmed;

      if (trimmed.startsWith("> ")) {
        const isImp = /important|warning/i.test(trimmed);
        const col = isImp ? "#a8222c" : ink.hex;
        ctx.strokeStyle = col;
        ctx.lineWidth = 1.6;
        drawWobblyLine(ctx, leftX + 10, y - 16, leftX + 10, y + 5, rng);
        if (isImp) {
          ctx.font = `bold 15px ${handFont}`;
          ctx.fillStyle = col;
          ctx.fillText("★", leftX - 9, y - 2);
        }
        x = leftX + 22;
        content = trimmed.slice(2);
      } else if (/^[-*]\s+/.test(trimmed)) {
        ctx.fillStyle = ink.hex;
        if (trimmed[0] === "-") {
          ctx.beginPath();
          ctx.arc(leftX + 11, y - 6, 2.5, 0, Math.PI * 2);
          ctx.fill();
        } else {
          ctx.strokeStyle = ink.hex;
          ctx.lineWidth = 1.6;
          drawWobblyLine(ctx, leftX + 6, y - 6, leftX + 15, y - 6, rng, 0.3);
        }
        x = leftX + 24;
        content = trimmed.slice(2);
      } else if (/^\d+\.\s+/.test(trimmed)) {
        const m = trimmed.match(/^(\d+)\.\s+(.*)$/);
        ctx.strokeStyle = ink.hex;
        ctx.lineWidth = 1.2;
        ctx.beginPath();
        ctx.ellipse(leftX + 13, y - 6, 8.5, 8.5, 0, 0, Math.PI * 2);
        ctx.stroke();
        drawGlyphText(m[1], leftX + 9.5, y - 2, `bold 14px ${handFont}`, ink.hex);
        x = leftX + 28;
        content = m[2];
      }

      const segs = parseInlineSegments(content);
      for (const seg of segs) {
        const fontStr = seg.code ? '14px "Courier Prime", monospace' : `${baseSize}px ${handFont}`;
        ctx.font = fontStr;
        const segW = ctx.measureText(seg.text).width;
        if (seg.hl && hlColor) {
          ctx.fillStyle = hlColor;
          ctx.fillRect(x - 2, y - baseSize * 0.72, segW + 5, baseSize * 0.96);
        }
        if (seg.code) {
          ctx.fillStyle = "rgba(220, 226, 236, 0.6)";
          ctx.fillRect(x - 2, y - 14, segW + 4, 18);
        }
        x = drawGlyphText(seg.text, x, y, fontStr, seg.code ? "#283448" : ink.hex);
      }
      y += lineH;
    }

    // Subtle warm gradient if scan effect is checked
    if (els.scanEffect.checked) {
      const grad = ctx.createLinearGradient(0, 0, w, h);
      grad.addColorStop(0, "rgba(255, 250, 235, 0.04)");
      grad.addColorStop(1, "rgba(180, 160, 128, 0.16)");
      ctx.fillStyle = grad;
      ctx.fillRect(0, 0, w, h);
    }
  }

  function updateAll() {
    els.customFontGroup.classList.toggle("hidden", els.font.value !== "custom");
    if (state.mode === "clipboard" || els.calibration.checked) {
      els.pathGroup.classList.add("hidden");
    } else {
      els.pathGroup.classList.remove("hidden");
      els.sourcePathLabel.textContent = state.mode === "watch" ? "Watch Folder" : "Input File";
    }
    els.cmdText.textContent = buildCommand();
    renderPreviewCanvas();
  }

  document.querySelectorAll("[data-mode]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-mode]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.mode = btn.dataset.mode;
      els.sourcePath.value = state.mode === "watch" ? "./inbox" : "tests/sample_notes.md";
      updateAll();
    });
  });

  document.querySelectorAll("[data-ink]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-ink]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.ink = btn.dataset.ink;
      updateAll();
    });
  });

  document.querySelectorAll("[data-hl]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-hl]").forEach((b) => b.classList.remove("active"));
      btn.classList.add("active");
      state.highlighter = btn.dataset.hl;
      updateAll();
    });
  });

  document.querySelectorAll("[data-shell]").forEach((btn) => {
    btn.addEventListener("click", () => {
      document.querySelectorAll("[data-shell]").forEach((b) => {
        b.classList.remove("active");
        b.setAttribute("aria-selected", "false");
      });
      btn.classList.add("active");
      btn.setAttribute("aria-selected", "true");
      state.shell = btn.dataset.shell;
      updateAll();
    });
  });

  [
    els.sourcePath,
    els.output,
    els.font,
    els.customFont,
    els.paper,
    els.seed,
    els.title,
    els.date,
    els.pageNumbers,
    els.redHeadings,
    els.scanEffect,
    els.offline,
    els.calibration,
    els.markdown,
  ].forEach((el) => {
    el.addEventListener("input", updateAll);
    el.addEventListener("change", updateAll);
  });

  els.copyBtn.addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(els.cmdText.textContent);
      els.copyBtn.textContent = "Copied";
      els.copyBtn.classList.add("copied");
      setTimeout(() => {
        els.copyBtn.textContent = "Copy";
        els.copyBtn.classList.remove("copied");
      }, 1500);
    } catch {
      const ta = document.createElement("textarea");
      ta.value = els.cmdText.textContent;
      document.body.appendChild(ta);
      ta.select();
      document.execCommand("copy");
      ta.remove();
      els.copyBtn.textContent = "Copied";
      setTimeout(() => (els.copyBtn.textContent = "Copy"), 1500);
    }
  });

  // Lightbox modal for full-resolution output inspection.
  function openLightbox(src, caption) {
    els.lightboxImg.src = src;
    els.lightboxImg.alt = caption;
    els.lightboxCap.textContent = caption;
    els.lightbox.classList.remove("hidden");
  }

  function closeLightbox() {
    els.lightbox.classList.add("hidden");
    els.lightboxImg.src = "";
  }

  document.querySelectorAll("[data-lightbox-src]").forEach((btn) => {
    btn.addEventListener("click", () => {
      openLightbox(btn.dataset.lightboxSrc, btn.dataset.lightboxCaption || "");
    });
  });

  els.lightboxClose.addEventListener("click", closeLightbox);
  els.lightbox.addEventListener("click", (e) => {
    if (e.target === els.lightbox) closeLightbox();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape") closeLightbox();
  });

  updateAll();
  if (document.fonts && document.fonts.ready) {
    document.fonts.ready.then(() => renderPreviewCanvas());
  }
})();
