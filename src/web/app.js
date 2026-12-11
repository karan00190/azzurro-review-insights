"use strict";

const byId = (id) => document.getElementById(id);
const property = byId("property");
const period = byId("period");
const start = byId("start");
const end = byId("end");
const number = new Intl.NumberFormat();
const dateLabel = new Intl.DateTimeFormat("en-AU", { day: "numeric", month: "short", timeZone: "UTC" });
const reportDate = new Intl.DateTimeFormat("en-AU", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });
const sydneyDate = new Intl.DateTimeFormat("en-AU", {
  year: "numeric", month: "2-digit", day: "2-digit", timeZone: "Australia/Sydney",
});
const formatDate = (iso) => dateLabel.format(new Date(iso + "T00:00:00Z"));
const dateRange = (span) => reportDate.formatRange(new Date(span.start + "T00:00:00Z"), new Date(span.end + "T00:00:00Z"));
const rating = (value) => value === null ? "—" : value.toFixed(1);
let dashboardRequest, feedRequest, chart, selected, page = 1;
let appliedSearch = "";
let topic = "";
let topicPolarity = "";
let feedTotal = 0;
let exporting = false;
let savedSamplePeriod = null;

function element(tag, text, className) {
  const node = document.createElement(tag);
  if (text !== undefined) node.textContent = text;
  if (className) node.className = className;
  return node;
}

function text(id, value) {
  byId(id).textContent = value;
}

function show(id, visible) {
  byId(id).hidden = !visible;
}

function action(label, handler, className) {
  const button = element("button", label, className);
  button.type = "button";
  button.addEventListener("click", handler);
  return button;
}

function today() {
  const pieces = Object.fromEntries(sydneyDate.formatToParts().map(({ type, value }) => [type, value]));
  return [pieces.year, pieces.month, pieces.day].join("-");
}

function shift(iso, days) {
  const date = new Date(iso + "T00:00:00Z");
  date.setUTCDate(date.getUTCDate() + days);
  return date.toISOString().slice(0, 10);
}

function desiredRange() {
  const current = today();
  const weekday = new Date(current + "T00:00:00Z").getUTCDay();
  const monday = shift(current, -((weekday + 6) % 7));
  if (period.value === "saved-sample" && savedSamplePeriod) return savedSamplePeriod;
  if (period.value === "previous") return { start: shift(monday, -7), end: shift(monday, -1) };
  if (period.value === "month") return { start: shift(current, -29), end: current };
  if (period.value === "custom") return { start: start.value, end: end.value };
  return { start: monday, end: shift(monday, 6) };
}

function paramsFor(range) {
  const params = new URLSearchParams({ from: range.start, to: range.end });
  if (property.value) params.set("property", property.value);
  return params;
}

async function api(endpoint, params, signal) {
  const response = await fetch("/api/" + endpoint + (params ? "?" + params : ""), { signal });
  if (!response.ok) {
    const payload = await response.json().catch(() => ({}));
    throw new Error(typeof payload.detail === "string" ? payload.detail : "Request could not be completed.");
  }
  return response.json();
}

function change(delta) {
  if (delta === null) return "Too few to compare";
  if (delta === 0) return "No change";
  return (delta > 0 ? "↑ " : "↓ ") + Math.abs(delta).toFixed(2) + " pts";
}

function renderOverview(summary, properties) {
  text("range", dateRange(summary.period) + " · Compared with " + dateRange(summary.previous_period) + " · Sydney time");
  text("average", rating(summary.current.average_rating));
  text("count", number.format(summary.current.review_count));
  text("previous-count", number.format(summary.previous.review_count) + " in the previous period");
  text("positive", number.format(summary.current.positive));
  text("negative", number.format(summary.current.negative));
  text("previous-positive", number.format(summary.previous.positive) + " in the previous period");
  text("previous-negative", number.format(summary.previous.negative) + " in the previous period");
  text("comparison", summary.rating_delta === null
    ? "Need " + summary.minimum_sample + " reviews in each period to compare"
    : change(summary.rating_delta) + " vs previous period");
  byId("property-rows").replaceChildren(...properties.items.map((item) => {
    const row = element("tr");
    const name = element("th");
    name.scope = "row";
    if (selected.get("property") === item.slug) {
      name.textContent = item.name;
      row.setAttribute("aria-current", "true");
    } else {
      name.append(action(item.name, () => {
        property.value = item.slug;
        applyFilters();
        property.focus();
      }, "property-link"));
    }
    const enough = item.current.review_count >= properties.minimum_sample;
    const flag = item.needs_attention ? "Needs attention" : enough ? "No alert" : "Small sample";
    const status = element("td");
    status.append(element("span", flag, "badge " + (item.needs_attention ? "warn" : enough ? "ok" : "neutral")));
    if (item.needs_attention) {
      const reasons = item.attention_reasons.map((reason) => reason === "rating_drop"
        ? "Rating fell"
        : Math.round(item.negative_share * 100) + "% negative reviews");
      status.append(element("p", reasons.join(" · "), "alert-reason"));
    }
    row.append(name, element("td", item.current.average_rating === null ? "—" : rating(item.current.average_rating) + " / 10"),
      element("td", change(item.rating_delta), item.rating_delta > 0 ? "up" : item.rating_delta < 0 ? "down" : ""),
      element("td", number.format(item.current.review_count)), element("td", item.top_complaint || "—"), status);
    const labels = ["Rating", "Change", "Reviews", "Top complaint", "Status"];
    labels.forEach((label, index) => { row.cells[index + 1].dataset.label = label; });
    return row;
  }));
}

function renderTrends(payload, context) {
  text("trend-period", context ? "Eight weeks ending with the selected week" : "Weekly counts within the selected dates");
  if (chart) chart.destroy();
  chart = null;
  const hasReviews = payload.items.some((week) => week.review_count > 0);
  show("trend-empty", !hasReviews);
  show("trend-chart", hasReviews && Boolean(window.Chart));
  show("trend-details", hasReviews);
  byId("trend-details").open = !window.Chart;
  byId("trend-rows").replaceChildren(...payload.items.map((week) => {
    const row = element("tr");
    row.append(element("td", formatDate(week.week_start)), element("td", number.format(week.positive)),
      element("td", number.format(week.negative)));
    return row;
  }));
  if (!hasReviews || !window.Chart) return;
  chart = new window.Chart(byId("trends"), {
    type: "bar",
    data: {
      labels: payload.items.map((week) => formatDate(week.week_start)),
      datasets: [
        { label: "Positive", data: payload.items.map((week) => week.positive), backgroundColor: "#087569", borderRadius: 4 },
        { label: "Negative", data: payload.items.map((week) => week.negative), backgroundColor: "#ae4342", borderRadius: 4 },
      ],
    },
    options: {
      responsive: true, maintainAspectRatio: false, animation: false,
      plugins: { legend: { display: false } },
      scales: { y: { beginAtZero: true, ticks: { precision: 0 } }, x: { grid: { display: false } } },
    },
  });
}

function renderTopics(topics, insights) {
  const complaints = topics.items.filter((item) => item.polarity === "neg");
  const maximum = Math.max(1, ...complaints.map((item) => item.review_count));
  byId("topics").replaceChildren(...complaints.map((item) => {
    const row = element("li");
    const button = action(undefined, () => drillDown(item.topic), "topic-button");
    button.dataset.topic = item.topic;
    button.setAttribute("aria-label", "View " + item.review_count + " reviews mentioning " + item.topic + " negatively");
    const track = element("span", undefined, "bar-track");
    const bar = element("span", undefined, "bar-fill");
    track.setAttribute("aria-hidden", "true");
    bar.style.width = (item.review_count / maximum * 100) + "%";
    track.append(bar);
    button.append(element("span", item.topic), track, element("strong", number.format(item.review_count)));
    row.append(button);
    return row;
  }));
  if (!complaints.length) byId("topics").append(element("li", "No complaint topics in this period."));
  const notes = insights.items.slice(0, 3).map((item) => element("p", item.sentence));
  if (insights.message) notes.unshift(element("p", insights.message));
  if (insights.items.length) {
    const [first] = insights.items;
    notes.push(action("Read negative reviews mentioning " + first.topic.toLowerCase(), () => drillDown(first.topic, "negative"), "insight-link"));
  }
  byId("insights").replaceChildren(...notes);
  show("insights", notes.length > 0);
  renderTopicFilter();
}

function renderFreshness(payload) {
  const control = byId("show-data");
  if (!payload) {
    control.dataset.state = "stale";
    control.disabled = true;
    text("freshness", "Data status unavailable");
    return;
  }
  const slug = selected.get("property");
  const list = slug ? payload.items.filter((item) => item.slug === slug) : payload.items;
  const incomplete = list.filter((item) => ["failed", "partial"].includes(item.latest_status));
  const current = list.filter((item) => item.freshness === "fresh" && item.latest_status === "ok").length;
  const hasSuccess = list.some((item) => item.last_success_at);
  const savedSample = Boolean(payload.saved_sample_period);
  control.dataset.state = payload.sample_data || savedSample || current === list.length ? "fresh" : hasSuccess ? "stale" : "never";
  text("freshness", payload.sample_data ? "Synthetic sample data"
    : savedSample ? "Saved Booking.com sample"
    : !hasSuccess ? "No successful collection"
    : incomplete.length ? "Collection needs attention"
    : current === list.length ? "Data up to date" : "Check data freshness");
  show("freshness-warning", !payload.sample_data && !savedSample && (incomplete.length > 0 || current < list.length));
  text("freshness-warning", incomplete.length
    ? "The latest collection was incomplete for " + incomplete.map((item) => item.name).join(", ") + ". The dashboard shows the reviews already available."
    : "Some properties have missing or older collections. Open the data status for details.");
  text("data-description", payload.sample_data
    ? "These are synthetic reviews for the local demo."
    : savedSample ? "These are real reviews imported from saved Booking.com pages. Full property coverage is unknown."
      : "Last successful collection or saved-page import. Dates and times are shown for Sydney.");
  const dates = new Intl.DateTimeFormat("en-AU", { dateStyle: "medium", timeStyle: "short", timeZone: "Australia/Sydney" });
  const statuses = { ok: "Completed", failed: "Failed", partial: "Partial", running: "In progress" };
  byId("data-properties").replaceChildren(...list.map((item) => {
    const row = element("li");
    const last = item.last_success_at ? dates.format(new Date(item.last_success_at)) : "None";
    const coverage = item.coverage_percent === null ? "Published total unavailable" : item.coverage_percent + "% of displayed review count";
    row.append(element("strong", item.name));
    if (!savedSample) {
      row.append(element("p", "Latest run · " + (statuses[item.latest_status] || "No run recorded")),
        element("p", "Last successful · " + last));
    }
    row.append(element("p", number.format(item.collected_reviews) + " reviews stored · " + coverage));
    return row;
  }));
  control.disabled = false;
}

async function loadDashboard(initialHealth) {
  if (dashboardRequest) dashboardRequest.abort();
  if (feedRequest) feedRequest.abort();
  dashboardRequest = new AbortController();
  const { signal } = dashboardRequest;
  const requested = desiredRange();
  const params = paramsFor(requested);
  const context = ["current", "previous"].includes(period.value);
  const trendParams = paramsFor(context ? { start: shift(requested.start, -49), end: requested.end } : requested);
  show("error", false);
  show("loading", true);
  show("freshness-warning", false);
  byId("dashboard").setAttribute("aria-busy", "true");
  try {
    const [summary, properties, trends, topics, insights, health] = await Promise.all([
      api("summary", params, signal), api("properties", params, signal), api("trends", trendParams, signal),
      api("topics", params, signal), api("insights", params, signal),
      initialHealth || api("health", null, signal).catch(() => null),
    ]);
    if (signal.aborted) return;
    if (property.options.length === 1) {
      for (const item of (health || properties).items) property.add(new Option(item.name, item.slug));
    }
    selected = new URLSearchParams(params);
    renderOverview(summary, properties);
    renderTopics(topics, insights);
    renderFreshness(health);
    show("dashboard", true);
    renderTrends(trends, context);
    page = 1;
    await loadFeed();
  } catch (error) {
    if (!signal.aborted) {
      text("error-text", selected ? error.message + " The dashboard shows the last loaded selection." : error.message);
      show("error", true);
      show("retry-dashboard", true);
    }
  } finally {
    if (!signal.aborted) {
      show("loading", false);
      byId("dashboard").setAttribute("aria-busy", "false");
    }
  }
}

function feedParams(pageNumber, pageSize) {
  const params = new URLSearchParams(selected);
  const sentiment = byId("sentiment").value;
  if (appliedSearch) params.set("q", appliedSearch);
  if (sentiment) params.set("sentiment", sentiment);
  if (topic) params.set("topic", topic);
  if (topicPolarity) params.set("topic_polarity", topicPolarity);
  params.set("page", pageNumber);
  params.set("page_size", pageSize);
  return params;
}

function renderTopicFilter() {
  const direction = topicPolarity === "neg" ? " · negative" : topicPolarity === "pos" ? " · positive" : "";
  text("topic-filter", topic + direction + " ×");
  byId("topic-filter").setAttribute("aria-label", "Clear " + topic + " topic filter");
  show("topic-filter", Boolean(topic));
  for (const button of document.querySelectorAll(".topic-button")) {
    button.setAttribute("aria-pressed", String(button.dataset.topic === topic && topicPolarity === "neg"));
  }
}

function setTopic(value, polarity = "") {
  topic = value;
  topicPolarity = polarity;
  renderTopicFilter();
  page = 1;
  loadFeed();
}

function drillDown(topic, sentiment = "") {
  appliedSearch = "";
  byId("query").value = "";
  byId("sentiment").value = sentiment;
  setTopic(topic, "neg");
  byId("feed-title").focus();
}

function renderReview(item) {
  const card = element("li");
  const row = element("div", undefined, "review-line");
  const title = element("div");
  title.append(element("h3", item.title || item.property_name),
    element("p", (item.title ? item.property_name + " · " : "") + formatDate(item.reviewed_on)));
  row.append(title, element("strong", rating(item.rating) + " / 10"));
  card.append(row);
  for (const [label, body] of [["Liked", item.liked_text], ["Disliked", item.disliked_text], ["", item.full_text], ["Property reply", item.owner_reply]]) {
    if (!body) continue;
    const line = element("p", undefined, "review-text " + (label === "Disliked" ? "disliked" : ""));
    if (label) line.append(element("strong", label));
    line.append(element("span", body));
    card.append(line);
  }
  const chips = element("div", undefined, "chips");
  for (const itemTopic of item.topics) {
    const label = itemTopic.topic + (itemTopic.polarity === "neg" ? " −" : " +");
    const chip = element("button", label, "chip " + (itemTopic.polarity === "neg" ? "negative" : ""));
    chip.type = "button";
    chip.addEventListener("click", () => {
      setTopic(itemTopic.topic, itemTopic.polarity);
      byId("topic-filter").focus();
    });
    chips.append(chip);
  }
  card.append(chips);
  return card;
}

async function loadFeed() {
  if (!selected) return;
  if (feedRequest) feedRequest.abort();
  feedRequest = new AbortController();
  const { signal } = feedRequest;
  const pageSize = 10;
  byId("export").disabled = true;
  byId("feed").replaceChildren();
  text("feed-count", "");
  text("feed-status", "Loading reviews…");
  show("feed-status", true);
  show("feed-actions", false);
  show("paging", false);
  try {
    const data = await api("reviews", feedParams(page, pageSize), signal);
    if (signal.aborted) return;
    feedTotal = data.total;
    text("feed-count", number.format(data.total) + (data.total === 1 ? " matching review" : " matching reviews"));
    text("feed-status", "No reviews match these filters.");
    show("feed-status", !data.items.length);
    const canClear = !data.items.length && Boolean(appliedSearch || topic || byId("sentiment").value);
    show("feed-actions", canClear);
    show("clear-feed", canClear);
    show("retry-feed", false);
    byId("feed").replaceChildren(...data.items.map(renderReview));
    const pageCount = Math.max(1, Math.ceil(data.total / pageSize));
    text("page-label", "Page " + data.page + " of " + pageCount);
    byId("back").disabled = data.page <= 1;
    byId("next").disabled = data.page >= pageCount;
    show("paging", pageCount > 1);
    byId("export").disabled = exporting || data.total === 0;
  } catch (error) {
    if (!signal.aborted) {
      feedTotal = 0;
      text("feed-status", "Could not load reviews. " + error.message);
      show("feed-actions", true);
      show("retry-feed", true);
      show("clear-feed", false);
    }
  }
}

function csvCell(value) {
  let content = String(value ?? "");
  if (/^\s*[=+@-]|^[\t\r]/.test(content)) content = "'" + content;
  return '"' + content.replaceAll('"', '""') + '"';
}

async function exportCsv() {
  const button = byId("export");
  const params = feedParams(1, 100);
  const fields = ["property_name", "reviewed_on", "rating", "title", "liked_text", "disliked_text", "full_text", "sentiment_label"];
  const lines = [fields.join(",")];
  exporting = true;
  button.disabled = true;
  try {
    while (true) {
      const data = await api("reviews", params);
      for (const review of data.items) lines.push(fields.map((field) => csvCell(review[field])).join(","));
      if (data.page * data.page_size >= data.total || !data.items.length) break;
      params.set("page", data.page + 1);
    }
    const url = URL.createObjectURL(new Blob([lines.join("\r\n")], { type: "text/csv;charset=utf-8" }));
    const link = element("a");
    link.href = url;
    link.download = "azzurro-reviews.csv";
    link.click();
    setTimeout(() => URL.revokeObjectURL(url), 1000);
  } catch (error) {
    text("feed-status", "Could not export reviews. " + error.message);
    show("feed-status", true);
  } finally {
    exporting = false;
    button.disabled = !feedTotal || !byId("feed").children.length;
  }
}

function applyFilters() {
  if (period.value === "custom" && (!start.value || !end.value || start.value > end.value)) {
    text("error-text", "Enter a start date on or before the end date.");
    show("error", true);
    show("retry-dashboard", false);
    return;
  }
  loadDashboard();
}

const initial = desiredRange();
start.value = initial.start;
end.value = initial.end;
period.addEventListener("change", () => {
  show("custom", period.value === "custom");
  if (period.value !== "custom") applyFilters();
});
property.addEventListener("change", applyFilters);
byId("filters").addEventListener("submit", (event) => { event.preventDefault(); applyFilters(); });
byId("feed-filters").addEventListener("submit", (event) => {
  event.preventDefault();
  appliedSearch = byId("query").value.trim();
  page = 1;
  loadFeed();
});
byId("sentiment").addEventListener("change", () => { page = 1; loadFeed(); });
byId("topic-filter").addEventListener("click", () => setTopic(""));
byId("clear-feed").addEventListener("click", () => {
  appliedSearch = "";
  byId("query").value = "";
  byId("sentiment").value = "";
  setTopic("");
  byId("query").focus();
});
byId("retry-feed").addEventListener("click", loadFeed);
byId("retry-dashboard").addEventListener("click", applyFilters);
byId("show-data").addEventListener("click", () => byId("data-dialog").showModal());
byId("back").addEventListener("click", () => { page -= 1; loadFeed(); });
byId("next").addEventListener("click", () => { page += 1; loadFeed(); });
byId("export").addEventListener("click", exportCsv);

async function initializeDashboard() {
  const health = await api("health").catch(() => null);
  if (health?.saved_sample_period) {
    savedSamplePeriod = health.saved_sample_period;
    period.add(new Option("Saved sample dates", "saved-sample"), 0);
    if (!dashboardRequest) period.value = "saved-sample";
  }
  if (!dashboardRequest) await loadDashboard(health);
}

initializeDashboard();
