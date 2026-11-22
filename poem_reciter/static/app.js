(() => {
    let currentPoem = null;
    let lastEvaluationResult = null;
    let currentGroupBy = "poem";
    let hintUsed = false;
    let hasSubmitted = false;
    let analysisLoaded = false;
    let analysisLoading = false;
    let hintTimeoutId = null;
    let hintCountdownIntervalId = null;

    const poemHeaderEl = document.getElementById("poem-header");
    const poemMetaEl = document.getElementById("poem-meta");
    const hintBoxEl = document.getElementById("hint-box");
    const hintLabelEl = document.getElementById("hint-label");
    const hintCountdownEl = document.getElementById("hint-countdown");
    const hintContentEl = document.getElementById("hint-content");
    const reciteForm = document.getElementById("recite-form");
    const answerInput = document.getElementById("answer-input");
    const submitBtn = document.getElementById("submit-btn");
    const hintBtn = document.getElementById("hint-btn");
    const nextBtn = document.getElementById("next-btn");
    const resultSection = document.getElementById("result-section");
    const resultBanner = document.getElementById("result-banner");
    const poemRollingStatsEl = document.getElementById("poem-rolling-stats");
    const comparisonBox = document.getElementById("comparison-box");
    const expectedTextEl = document.getElementById("expected-text");
    const submittedTextEl = document.getElementById("submitted-text");
    const lineDiffBox = document.getElementById("line-diff-box");
    const lineDiffList = document.getElementById("line-diff-list");
    const analyzeBtn = document.getElementById("analyze-btn");
    const analysisBoxEl = document.getElementById("analysis-box");
    const analysisMetaBadgeEl = document.getElementById("analysis-meta-badge");
    const refreshAnalysisBtn = document.getElementById("refresh-analysis-btn");
    const analysisStatusEl = document.getElementById("analysis-status");
    const analysisContentEl = document.getElementById("analysis-content");
    const analysisOverallArcEl = document.getElementById("analysis-overall-arc");
    const analysisLinesListEl = document.getElementById("analysis-lines-list");

    const statsSummaryTextEl = document.getElementById("stats-summary-text");
    const statsSortSelect = document.getElementById("stats-sort-select");
    const recitedOnlyToggle = document.getElementById("recited-only-toggle");
    const statsTabs = document.querySelectorAll(".stats-tab");
    const statsTableHeadRow = document.getElementById("stats-table-head-row");
    const statsTableBody = document.getElementById("stats-table-body");

    let lastStatsData = null;
    let expandedStatsPoemId = null;
    const statsAnalysisCache = new Map();
    const statsAnalysisState = new Map();

    function formatPct(value) {
        if (value === null || value === undefined || Number.isNaN(value)) {
            return "—";
        }
        return `${(value * 100).toFixed(1)}%`;
    }

    function formatPoemPromptMeta(poem) {
        const parts = [];
        if (poem.line_count) {
            parts.push(`共 ${poem.line_count} 句`);
        }
        if (poem.char_count) {
            parts.push(`${poem.char_count} 字`);
        }
        if (poem.poem_stats && poem.poem_stats.attempt_count > 0) {
            const st = poem.poem_stats;
            parts.push(`已背 ${st.attempt_count} 次（平均正确率 ${formatPct(st.avg_accuracy)}）`);
        } else {
            parts.push("尚未背诵");
        }
        return parts.join(" · ");
    }

    function clearHintTimers() {
        if (hintTimeoutId !== null) {
            clearTimeout(hintTimeoutId);
            hintTimeoutId = null;
        }
        if (hintCountdownIntervalId !== null) {
            clearInterval(hintCountdownIntervalId);
            hintCountdownIntervalId = null;
        }
    }

    function hideHintBox() {
        clearHintTimers();
        if (hintBoxEl) {
            hintBoxEl.classList.add("hidden");
        }
        if (hintContentEl) {
            hintContentEl.innerHTML = "";
        }
        if (hintCountdownEl) {
            hintCountdownEl.textContent = "";
        }
    }

    function renderHintContent(hintData) {
        if (!hintContentEl) {
            return;
        }
        hintContentEl.innerHTML = "";
        if (Array.isArray(hintData.hint_lines) && hintData.hint_lines.length > 0) {
            for (const lineTokens of hintData.hint_lines) {
                const lineDiv = document.createElement("div");
                lineDiv.className = "hint-line";
                for (const token of lineTokens) {
                    const span = document.createElement("span");
                    if (token.type === "revealed") {
                        span.className = "hint-char-revealed";
                    } else if (token.type === "masked") {
                        span.className = "hint-char-masked";
                    }
                    span.textContent = token.char;
                    lineDiv.appendChild(span);
                }
                hintContentEl.appendChild(lineDiv);
            }
        } else if (hintData.hint_text) {
            hintContentEl.textContent = hintData.hint_text;
        }
    }

    async function requestHint() {
        if (!currentPoem || hintUsed || hasSubmitted || !hintBtn) {
            return;
        }

        hintUsed = true;
        hintBtn.disabled = true;
        hintBtn.textContent = "获取提示…";

        try {
            const payload = currentPoem.round_id ? { round_id: currentPoem.round_id } : {};
            const response = await fetch(`/api/poems/${currentPoem.id}/hint`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });

            if (response.status === 409) {
                hintBtn.textContent = "已用提示";
                return;
            }
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }

            const hintData = await response.json();
            const durationSec = hintData.duration_seconds || 5;

            if (hintLabelEl) {
                hintLabelEl.textContent = `提示（显示 ${hintData.revealed_chars}/${hintData.total_chars} 字）`;
            }
            renderHintContent(hintData);
            if (hintBoxEl) {
                hintBoxEl.classList.remove("hidden");
            }

            let remaining = durationSec;
            const updateCountdownUI = () => {
                if (hintCountdownEl) {
                    hintCountdownEl.textContent = `${remaining} 秒后消失`;
                }
                hintBtn.textContent = `提示（${remaining}s）`;
            };
            updateCountdownUI();

            hintCountdownIntervalId = setInterval(() => {
                remaining -= 1;
                if (remaining > 0) {
                    updateCountdownUI();
                }
            }, 1000);

            hintTimeoutId = setTimeout(() => {
                hideHintBox();
                hintBtn.textContent = "已用提示";
            }, durationSec * 1000);

            answerInput.focus();
        } catch (err) {
            hintUsed = false;
            hintBtn.disabled = false;
            hintBtn.textContent = "提示";
        }
    }

    function resetAnalysisView() {
        analysisLoaded = false;
        analysisLoading = false;
        lastEvaluationResult = null;
        if (analyzeBtn) {
            analyzeBtn.disabled = false;
            analyzeBtn.textContent = "开启逐句剖析解读";
            analyzeBtn.classList.remove("hidden");
        }
        if (analysisBoxEl) {
            analysisBoxEl.classList.add("hidden");
        }
        if (analysisMetaBadgeEl) {
            analysisMetaBadgeEl.textContent = "";
            analysisMetaBadgeEl.classList.add("hidden");
        }
        if (refreshAnalysisBtn) {
            refreshAnalysisBtn.disabled = false;
            refreshAnalysisBtn.classList.add("hidden");
        }
        if (analysisStatusEl) {
            analysisStatusEl.textContent = "";
            analysisStatusEl.className = "analysis-status hidden";
        }
        if (analysisContentEl) {
            analysisContentEl.classList.add("hidden");
        }
        if (analysisOverallArcEl) {
            analysisOverallArcEl.textContent = "";
        }
        if (analysisLinesListEl) {
            analysisLinesListEl.innerHTML = "";
        }
    }

    function renderAnalysis(data) {
        if (!analysisBoxEl || !analysisContentEl || !analysisOverallArcEl || !analysisLinesListEl) {
            return;
        }
        analysisBoxEl.classList.remove("hidden");
        if (analysisStatusEl) {
            analysisStatusEl.className = "analysis-status hidden";
            analysisStatusEl.textContent = "";
        }

        if (analysisMetaBadgeEl) {
            analysisMetaBadgeEl.textContent = data.cached ? "本地缓存秒开" : "Kimi 新生成并已缓存";
            analysisMetaBadgeEl.classList.remove("hidden");
        }
        if (refreshAnalysisBtn) {
            refreshAnalysisBtn.disabled = false;
            refreshAnalysisBtn.classList.remove("hidden");
        }

        analysisOverallArcEl.textContent = data.overall_arc || "";
        analysisLinesListEl.innerHTML = "";

        const missedLineNums = new Set();
        if (lastEvaluationResult && Array.isArray(lastEvaluationResult.line_comparisons)) {
            for (const lc of lastEvaluationResult.line_comparisons) {
                if (!lc.is_correct && lc.total_chars > 0) {
                    missedLineNums.add(lc.line_number);
                }
            }
        }

        const lines = Array.isArray(data.lines) ? data.lines : [];
        for (const item of lines) {
            const li = document.createElement("li");
            const needsFocus = missedLineNums.has(item.line_number);
            li.className = `analysis-line-card${needsFocus ? " needs-focus" : ""}`;

            const topRow = document.createElement("div");
            topRow.className = "analysis-line-top";

            const verseSpan = document.createElement("span");
            verseSpan.className = "analysis-verse";
            verseSpan.textContent = `第 ${item.line_number} 句：${item.text}`;
            topRow.appendChild(verseSpan);

            if (needsFocus) {
                const tagSpan = document.createElement("span");
                tagSpan.className = "analysis-focus-tag";
                tagSpan.textContent = "本轮待巩固";
                topRow.appendChild(tagSpan);
            }
            li.appendChild(topRow);

            const meaningRow = document.createElement("p");
            meaningRow.className = "analysis-detail-row";
            const meaningTag = document.createElement("span");
            meaningTag.className = "analysis-detail-tag";
            meaningTag.textContent = "画面释义：";
            meaningRow.appendChild(meaningTag);
            meaningRow.appendChild(document.createTextNode(item.meaning || ""));
            li.appendChild(meaningRow);

            const anchorRow = document.createElement("p");
            anchorRow.className = "analysis-detail-row";
            const anchorTag = document.createElement("span");
            anchorTag.className = "analysis-detail-tag";
            anchorTag.textContent = "记忆锚点：";
            anchorRow.appendChild(anchorTag);
            anchorRow.appendChild(document.createTextNode(item.memory_anchor || ""));
            li.appendChild(anchorRow);

            analysisLinesListEl.appendChild(li);
        }

        analysisContentEl.classList.remove("hidden");
    }

    async function requestAnalysis(forceRefresh = false) {
        if (!currentPoem || !hasSubmitted || analysisLoading) {
            return;
        }
        if (analysisLoaded && !forceRefresh) {
            if (analysisBoxEl) {
                const isHidden = analysisBoxEl.classList.toggle("hidden");
                if (analyzeBtn) {
                    analyzeBtn.textContent = isHidden ? "展开逐句剖析解读" : "收起逐句剖析解读";
                }
            }
            return;
        }

        analysisLoading = true;
        if (analyzeBtn) {
            analyzeBtn.disabled = true;
            analyzeBtn.textContent = "正在生成剖析…";
        }
        if (refreshAnalysisBtn) {
            refreshAnalysisBtn.disabled = true;
        }
        if (analysisBoxEl) {
            analysisBoxEl.classList.remove("hidden");
        }
        if (analysisStatusEl) {
            analysisStatusEl.className = "analysis-status";
            analysisStatusEl.textContent = forceRefresh
                ? "正在调用 Kimi 重新生成逐句剖析解读，请稍候…"
                : "正在加载逐句剖析解读（首次生成约需数秒，生成后将自动缓存）…";
        }

        try {
            const payload = { force_refresh: Boolean(forceRefresh) };
            if (currentPoem.round_id) {
                payload.round_id = currentPoem.round_id;
            }
            const response = await fetch(`/api/poems/${currentPoem.id}/analysis`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(data.error || `HTTP ${response.status}`);
            }

            analysisLoaded = true;
            statsAnalysisCache.set(currentPoem.id, data);
            statsAnalysisState.set(currentPoem.id, { status: "loaded", data });
            renderAnalysis(data);
            if (analyzeBtn) {
                analyzeBtn.textContent = "收起逐句剖析解读";
            }
            loadStats();
        } catch (err) {
            if (analysisStatusEl) {
                analysisStatusEl.className = "analysis-status error";
                analysisStatusEl.textContent = err.message || "获取逐句剖析失败，请重试。";
            }
            if (analyzeBtn) {
                analyzeBtn.textContent = analysisLoaded ? "收起逐句剖析解读" : "开启逐句剖析解读";
            }
        } finally {
            analysisLoading = false;
            if (analyzeBtn) {
                analyzeBtn.disabled = false;
            }
            if (refreshAnalysisBtn) {
                refreshAnalysisBtn.disabled = false;
            }
        }
    }

    function resetResultView() {
        resultSection.classList.add("hidden");
        poemRollingStatsEl.classList.add("hidden");
        comparisonBox.classList.add("hidden");
        lineDiffBox.classList.add("hidden");
        resultBanner.textContent = "";
        resultBanner.className = "result-banner";
        poemRollingStatsEl.textContent = "";
        expectedTextEl.textContent = "";
        submittedTextEl.textContent = "";
        lineDiffList.innerHTML = "";
        resetAnalysisView();
    }

    async function loadRandomPoem() {
        submitBtn.disabled = true;
        submitBtn.textContent = "提交核对";
        nextBtn.disabled = true;
        if (hintBtn) {
            hintBtn.disabled = true;
        }
        hideHintBox();
        hintUsed = false;
        hasSubmitted = false;
        answerInput.readOnly = false;
        resetResultView();

        let loadedOk = false;
        const query = currentPoem ? `?exclude=${encodeURIComponent(currentPoem.id)}` : "";
        try {
            const response = await fetch(`/api/poems/random${query}`);
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            currentPoem = await response.json();
            loadedOk = true;
            expandedStatsPoemId = null;
            for (const [pid, st] of statsAnalysisState.entries()) {
                if (st.status === "error") {
                    statsAnalysisState.delete(pid);
                }
            }
            if (lastStatsData) {
                renderStats(lastStatsData);
            }
            poemHeaderEl.textContent = currentPoem.header;
            poemMetaEl.textContent = formatPoemPromptMeta(currentPoem);
            answerInput.value = "";
            answerInput.rows = Math.max(4, Math.min(12, (currentPoem.line_count || 4) + 1));
            if (hintBtn) {
                hintBtn.textContent = "提示";
            }
            answerInput.focus();
        } catch (err) {
            poemHeaderEl.textContent = "加载失败，请刷新页面重试";
            poemMetaEl.textContent = "";
        } finally {
            nextBtn.disabled = false;
            if (loadedOk) {
                submitBtn.disabled = false;
                if (hintBtn) {
                    hintBtn.disabled = false;
                }
            }
        }
    }

    async function submitAnswer(event) {
        if (event) {
            event.preventDefault();
        }
        if (!currentPoem || hasSubmitted) {
            return;
        }

        submitBtn.disabled = true;
        try {
            const payload = { answer: answerInput.value };
            if (currentPoem.round_id) {
                payload.round_id = currentPoem.round_id;
            }
            const response = await fetch(`/api/poems/${currentPoem.id}/check`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            if (response.status === 409) {
                hasSubmitted = true;
                submitBtn.textContent = "已提交";
                answerInput.readOnly = true;
                if (hintBtn) {
                    hintBtn.disabled = true;
                }
                return;
            }
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            const result = await response.json();
            hasSubmitted = true;
            submitBtn.textContent = "已提交";
            answerInput.readOnly = true;
            hideHintBox();
            if (hintBtn) {
                hintBtn.disabled = true;
                if (hintUsed) {
                    hintBtn.textContent = "已用提示";
                }
            }
            if (result.poem_stats && currentPoem) {
                currentPoem.poem_stats = result.poem_stats;
                poemMetaEl.textContent = formatPoemPromptMeta(currentPoem);
            }
            renderResult(result);
            loadStats();
            nextBtn.focus();
        } catch (err) {
            submitBtn.disabled = false;
            resultSection.classList.remove("hidden");
            resultBanner.className = "result-banner incorrect";
            resultBanner.textContent = "提交核对失败，请重试。";
        }
    }

    function renderResult(result) {
        lastEvaluationResult = result;
        resultSection.classList.remove("hidden");

        const totalChars = result.total_chars ?? 0;
        const correctChars = result.correct_chars ?? 0;
        const wrongChars = result.wrong_chars ?? 0;
        const extraChars = result.extra_chars ?? 0;
        const accuracyText = formatPct(result.accuracy ?? (result.is_correct ? 1 : 0));
        const extraNote = extraChars > 0 ? `，多写 ${extraChars} 字（已倒扣）` : "";

        if (result.poem_stats) {
            const st = result.poem_stats;
            poemRollingStatsEl.textContent =
                `本诗累计背诵 ${st.attempt_count} 次（全对 ${st.perfect_count} 次） · ` +
                `平均正确率 ${formatPct(st.avg_accuracy)} · ` +
                `累计字数正确率 ${formatPct(st.char_accuracy)}（${st.correct_chars}/${st.total_chars} 字）`;
            poemRollingStatsEl.classList.remove("hidden");
        }

        if (result.is_correct) {
            resultBanner.className = "result-banner correct";
            resultBanner.textContent = `正确！本次正确率 ${accuracyText}（对 ${correctChars}/${totalChars} 字）`;
            comparisonBox.classList.add("hidden");
            lineDiffBox.classList.add("hidden");
            return;
        }

        resultBanner.className = "result-banner incorrect";
        resultBanner.textContent =
            `本次正确率 ${accuracyText}（共 ${totalChars} 字：对 ${correctChars} 字，错/漏 ${wrongChars} 字${extraNote}）`;

        expectedTextEl.textContent = result.expected_text;
        submittedTextEl.textContent = result.submitted_text || "（未输入内容）";
        comparisonBox.classList.remove("hidden");

        lineDiffList.innerHTML = "";
        if (Array.isArray(result.line_comparisons) && result.line_comparisons.length > 0) {
            for (const item of result.line_comparisons) {
                const li = document.createElement("li");
                li.className = `line-diff-item ${item.is_correct ? "match" : "mismatch"}`;
                const lineTotal = item.total_chars ?? 0;
                const lineCorrect = item.correct_chars ?? 0;
                const lineExtra = item.extra_chars ?? 0;
                const scoreTag = lineTotal > 0
                    ? `（对 ${lineCorrect}/${lineTotal} 字${lineExtra > 0 ? `，多写 ${lineExtra} 字` : ""}）`
                    : `（多出整行 ${lineExtra} 字）`;

                if (item.is_correct) {
                    li.textContent = `第 ${item.line_number} 句：✓ ${item.expected} ${scoreTag}`;
                } else {
                    const actualDisplay = item.actual || "（空）";
                    li.textContent =
                        `第 ${item.line_number} 句：✗ 您的输入「${actualDisplay}」 → 原句「${item.expected || "（无此句）"}」 ${scoreTag}`;
                }
                lineDiffList.appendChild(li);
            }
            lineDiffBox.classList.remove("hidden");
        }
    }

    async function loadStats() {
        const recitedOnly = recitedOnlyToggle && recitedOnlyToggle.checked ? "1" : "0";
        try {
            const response = await fetch(
                `/api/stats?group_by=${encodeURIComponent(currentGroupBy)}&recited_only=${recitedOnly}`
            );
            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }
            const data = await response.json();
            renderStats(data);
        } catch (err) {
            if (statsSummaryTextEl) {
                statsSummaryTextEl.textContent = "统计数据加载失败";
            }
        }
    }

    function sortStatsItems(items) {
        const mode = statsSortSelect ? statsSortSelect.value : "default";
        const cloned = [...items];
        if (mode === "default") {
            return cloned;
        }
        return cloned.sort((a, b) => {
            const aRecited = (a.attempt_count || 0) > 0 ? 1 : 0;
            const bRecited = (b.attempt_count || 0) > 0 ? 1 : 0;
            if (aRecited !== bRecited) {
                return bRecited - aRecited;
            }
            if (mode === "acc_asc") {
                const aAcc = a.avg_accuracy ?? 1;
                const bAcc = b.avg_accuracy ?? 1;
                if (aAcc !== bAcc) {
                    return aAcc - bAcc;
                }
                return (a.char_accuracy ?? 1) - (b.char_accuracy ?? 1);
            }
            if (mode === "acc_desc") {
                const aAcc = a.avg_accuracy ?? -1;
                const bAcc = b.avg_accuracy ?? -1;
                if (aAcc !== bAcc) {
                    return bAcc - aAcc;
                }
                return (b.char_accuracy ?? -1) - (a.char_accuracy ?? -1);
            }
            if (mode === "attempts_desc") {
                return (b.attempt_count || 0) - (a.attempt_count || 0);
            }
            return 0;
        });
    }

    function populateStatsAnalysisPanel(panelEl, item, analysisData) {
        panelEl.innerHTML = "";

        const headerDiv = document.createElement("div");
        headerDiv.className = "analysis-header";

        const titleGroup = document.createElement("div");
        titleGroup.className = "analysis-title-group";
        const h3 = document.createElement("h3");
        h3.textContent = `《${item.title || item.header}》逐句剖析与记忆脉络`;
        titleGroup.appendChild(h3);

        const badge = document.createElement("span");
        badge.className = "analysis-meta-badge";
        badge.textContent = analysisData.cached ? "本地缓存秒开" : "Kimi 新生成并已缓存";
        titleGroup.appendChild(badge);
        headerDiv.appendChild(titleGroup);

        const refreshBtn = document.createElement("button");
        refreshBtn.type = "button";
        refreshBtn.className = "btn-link";
        refreshBtn.textContent = "重新生成";
        refreshBtn.addEventListener("click", () => {
            triggerStatsPoemAnalysis(item, true);
        });
        headerDiv.appendChild(refreshBtn);
        panelEl.appendChild(headerDiv);

        const arcBox = document.createElement("div");
        arcBox.className = "analysis-arc-box";
        const arcLabel = document.createElement("span");
        arcLabel.className = "analysis-section-label";
        arcLabel.textContent = "全诗脉络与抓手";
        const arcText = document.createElement("p");
        arcText.className = "analysis-arc-text";
        arcText.textContent = analysisData.overall_arc || "";
        arcBox.appendChild(arcLabel);
        arcBox.appendChild(arcText);
        panelEl.appendChild(arcBox);

        const ol = document.createElement("ol");
        ol.className = "analysis-lines-list";
        const lines = Array.isArray(analysisData.lines) ? analysisData.lines : [];
        for (const lineItem of lines) {
            const li = document.createElement("li");
            li.className = "analysis-line-card";

            const topRow = document.createElement("div");
            topRow.className = "analysis-line-top";
            const verseSpan = document.createElement("span");
            verseSpan.className = "analysis-verse";
            verseSpan.textContent = `第 ${lineItem.line_number} 句：${lineItem.text}`;
            topRow.appendChild(verseSpan);
            li.appendChild(topRow);

            const meaningRow = document.createElement("p");
            meaningRow.className = "analysis-detail-row";
            const meaningTag = document.createElement("span");
            meaningTag.className = "analysis-detail-tag";
            meaningTag.textContent = "画面释义：";
            meaningRow.appendChild(meaningTag);
            meaningRow.appendChild(document.createTextNode(lineItem.meaning || ""));
            li.appendChild(meaningRow);

            const anchorRow = document.createElement("p");
            anchorRow.className = "analysis-detail-row";
            const anchorTag = document.createElement("span");
            anchorTag.className = "analysis-detail-tag";
            anchorTag.textContent = "记忆锚点：";
            anchorRow.appendChild(anchorTag);
            anchorRow.appendChild(document.createTextNode(lineItem.memory_anchor || ""));
            li.appendChild(anchorRow);

            ol.appendChild(li);
        }
        panelEl.appendChild(ol);
    }

    async function triggerStatsPoemAnalysis(item, forceRefresh = false) {
        const currentState = statsAnalysisState.get(item.poem_id);
        if (currentState && currentState.status === "loading") {
            return;
        }

        if (!forceRefresh && statsAnalysisCache.has(item.poem_id)) {
            const cached = Object.assign({}, statsAnalysisCache.get(item.poem_id), { cached: true });
            statsAnalysisState.set(item.poem_id, { status: "loaded", data: cached });
            if (lastStatsData) {
                renderStats(lastStatsData);
            }
            return;
        }

        statsAnalysisState.set(item.poem_id, {
            status: "loading",
            forceRefresh: Boolean(forceRefresh),
        });
        if (lastStatsData) {
            renderStats(lastStatsData);
        }

        try {
            const payload = { force_refresh: Boolean(forceRefresh) };
            if (currentPoem && currentPoem.round_id) {
                payload.active_round_id = currentPoem.round_id;
            }
            const response = await fetch(`/api/poems/${item.poem_id}/analysis`, {
                method: "POST",
                headers: { "Content-Type": "application/json" },
                body: JSON.stringify(payload),
            });
            const data = await response.json().catch(() => ({}));
            if (!response.ok) {
                throw new Error(data.error || `HTTP ${response.status}`);
            }

            statsAnalysisCache.set(item.poem_id, data);
            statsAnalysisState.set(item.poem_id, { status: "loaded", data });
            item.has_analysis = true;
            if (lastStatsData) {
                renderStats(lastStatsData);
            }
        } catch (err) {
            statsAnalysisState.set(item.poem_id, {
                status: "error",
                error: err.message || "获取逐句剖析失败，请重试。",
            });
            if (lastStatsData) {
                renderStats(lastStatsData);
            }
        }
    }

    function createStatsAnalysisRow(item) {
        const detailTr = document.createElement("tr");
        detailTr.className = "stats-analysis-row";
        detailTr.dataset.poemId = String(item.poem_id);

        const td = document.createElement("td");
        td.colSpan = 5;

        const panelEl = document.createElement("div");
        panelEl.className = "analysis-box stats-analysis-panel";

        const state = statsAnalysisState.get(item.poem_id);
        if (state && state.status === "loaded" && state.data) {
            populateStatsAnalysisPanel(panelEl, item, state.data);
        } else if (state && state.status === "error") {
            const statusDiv = document.createElement("div");
            statusDiv.className = "analysis-status error";
            statusDiv.textContent = `${state.error} `;
            const retryBtn = document.createElement("button");
            retryBtn.type = "button";
            retryBtn.className = "btn-link";
            retryBtn.textContent = "点击重试";
            retryBtn.addEventListener("click", () => {
                triggerStatsPoemAnalysis(item, false);
            });
            statusDiv.appendChild(retryBtn);
            panelEl.appendChild(statusDiv);
        } else {
            const statusDiv = document.createElement("div");
            statusDiv.className = "analysis-status";
            statusDiv.textContent = state && state.forceRefresh
                ? "正在调用 Kimi 重新生成逐句剖析解读，请稍候…"
                : "正在加载逐句剖析解读（首次生成约需数秒，生成后将自动缓存）…";
            panelEl.appendChild(statusDiv);
        }

        td.appendChild(panelEl);
        detailTr.appendChild(td);
        return detailTr;
    }

    function renderStats(data) {
        lastStatsData = data;
        const s = data.summary || {};
        if (statsSummaryTextEl) {
            if (s.attempt_count > 0) {
                statsSummaryTextEl.textContent =
                    `已背 ${s.recited_poems}/${s.total_poems} 首 · 累计背诵 ${s.attempt_count} 次（全对 ${s.perfect_count} 次） · ` +
                    `整体平均正确率 ${formatPct(s.avg_accuracy)} · 累计字数正确率 ${formatPct(s.char_accuracy)}（${s.correct_chars}/${s.total_chars} 字）`;
            } else {
                statsSummaryTextEl.textContent = `共收录 ${s.total_poems || 0} 首诗词 · 暂无背诵记录`;
            }
        }

        if (!statsTableHeadRow || !statsTableBody) {
            return;
        }

        if (currentGroupBy === "poem") {
            statsTableHeadRow.innerHTML = `
                <th>诗词</th>
                <th>背诵次数</th>
                <th>平均正确率 (B)</th>
                <th>累计字数正确率 (A)</th>
                <th>逐句剖析</th>
            `;
        } else if (currentGroupBy === "author") {
            statsTableHeadRow.innerHTML = `
                <th>作者</th>
                <th>已背/总首数</th>
                <th>背诵次数</th>
                <th>平均正确率 (B)</th>
                <th>累计字数正确率 (A)</th>
            `;
        } else {
            statsTableHeadRow.innerHTML = `
                <th>朝代</th>
                <th>已背/总首数</th>
                <th>背诵次数</th>
                <th>平均正确率 (B)</th>
                <th>累计字数正确率 (A)</th>
            `;
        }

        const rawItems = data.items || [];
        const items = sortStatsItems(rawItems);
        const colSpan = 5;
        if (items.length === 0) {
            statsTableBody.innerHTML = `<tr><td colspan="${colSpan}" class="stats-empty">暂无符合条件的背诵记录</td></tr>`;
            return;
        }

        statsTableBody.innerHTML = "";
        for (const item of items) {
            const tr = document.createElement("tr");
            const avgAccText = formatPct(item.avg_accuracy);
            const charAccText = item.attempt_count > 0
                ? `${formatPct(item.char_accuracy)}（${item.correct_chars}/${item.total_chars} 字）`
                : "—";
            const attemptText = item.attempt_count > 0
                ? `${item.attempt_count} 次（全对 ${item.perfect_count}）`
                : "0 次";

            if (currentGroupBy === "poem") {
                const tdHeader = document.createElement("td");
                tdHeader.textContent = `${item.header} `;
                const charSpan = document.createElement("span");
                charSpan.className = "accuracy-secondary";
                charSpan.textContent = `(${item.char_count}字)`;
                tdHeader.appendChild(charSpan);

                const tdAttempt = document.createElement("td");
                tdAttempt.textContent = attemptText;

                const tdAvg = document.createElement("td");
                tdAvg.className = "accuracy-primary";
                tdAvg.textContent = avgAccText;

                const tdChar = document.createElement("td");
                tdChar.className = "accuracy-secondary";
                tdChar.textContent = charAccText;

                const tdAction = document.createElement("td");
                const actionBtn = document.createElement("button");
                actionBtn.type = "button";

                const isCurrentPoem = Boolean(currentPoem && item.poem_id === currentPoem.id);
                const isExpanded = !isCurrentPoem && expandedStatsPoemId === item.poem_id;

                actionBtn.className = `btn-table-analysis${item.has_analysis ? " cached" : ""}`;
                if (isCurrentPoem) {
                    actionBtn.disabled = true;
                    if (!hasSubmitted) {
                        actionBtn.textContent = "背诵中";
                        actionBtn.title = "当前正在上方背诵此诗，请先提交核对后再查看剖析";
                    } else {
                        actionBtn.textContent = "见上方";
                        actionBtn.title = "本诗当前停留在上方结果区，请直接在上方查看逐句剖析";
                    }
                } else {
                    actionBtn.textContent = isExpanded
                        ? "收起剖析"
                        : item.has_analysis
                        ? "查看剖析"
                        : "逐句剖析";
                    actionBtn.addEventListener("click", () => {
                        if (expandedStatsPoemId === item.poem_id) {
                            expandedStatsPoemId = null;
                            renderStats(lastStatsData);
                        } else {
                            expandedStatsPoemId = item.poem_id;
                            const st = statsAnalysisState.get(item.poem_id);
                            if (st && st.status === "loaded") {
                                renderStats(lastStatsData);
                            } else {
                                triggerStatsPoemAnalysis(item, false);
                            }
                        }
                    });
                }
                tdAction.appendChild(actionBtn);

                tr.appendChild(tdHeader);
                tr.appendChild(tdAttempt);
                tr.appendChild(tdAvg);
                tr.appendChild(tdChar);
                tr.appendChild(tdAction);
                statsTableBody.appendChild(tr);

                if (isExpanded) {
                    statsTableBody.appendChild(createStatsAnalysisRow(item));
                }
            } else if (currentGroupBy === "author") {
                const label = item.dynasty ? `【${item.dynasty}】${item.key}` : item.key;
                tr.innerHTML = `
                    <td>${label}</td>
                    <td>${item.recited_poems} / ${item.total_poems} 首</td>
                    <td>${attemptText}</td>
                    <td class="accuracy-primary">${avgAccText}</td>
                    <td class="accuracy-secondary">${charAccText}</td>
                `;
                statsTableBody.appendChild(tr);
            } else {
                tr.innerHTML = `
                    <td>${item.key}</td>
                    <td>${item.recited_poems} / ${item.total_poems} 首</td>
                    <td>${attemptText}</td>
                    <td class="accuracy-primary">${avgAccText}</td>
                    <td class="accuracy-secondary">${charAccText}</td>
                `;
                statsTableBody.appendChild(tr);
            }
        }
    }

    for (const tab of statsTabs) {
        tab.addEventListener("click", () => {
            currentGroupBy = tab.dataset.groupBy || "poem";
            expandedStatsPoemId = null;
            for (const t of statsTabs) {
                const isActive = t === tab;
                t.classList.toggle("active", isActive);
                t.setAttribute("aria-selected", isActive ? "true" : "false");
            }
            loadStats();
        });
    }

    if (statsSortSelect) {
        statsSortSelect.addEventListener("change", () => {
            if (lastStatsData) {
                renderStats(lastStatsData);
            } else {
                loadStats();
            }
        });
    }

    if (recitedOnlyToggle) {
        recitedOnlyToggle.addEventListener("change", loadStats);
    }

    reciteForm.addEventListener("submit", submitAnswer);
    if (hintBtn) {
        hintBtn.addEventListener("click", requestHint);
    }
    if (analyzeBtn) {
        analyzeBtn.addEventListener("click", () => requestAnalysis(false));
    }
    if (refreshAnalysisBtn) {
        refreshAnalysisBtn.addEventListener("click", () => requestAnalysis(true));
    }
    nextBtn.addEventListener("click", loadRandomPoem);

    answerInput.addEventListener("keydown", (event) => {
        if ((event.ctrlKey || event.metaKey) && event.key === "Enter") {
            submitAnswer(event);
        }
    });

    loadRandomPoem();
    loadStats();
})();
