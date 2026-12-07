// Filters the diary by list: a chip (or a list card) shows the entries whose data-topics
// contain its topic; a year hides when none of its entries show, and a month's calendar
// shows only on its first visible entry.
const chips = document.querySelectorAll(".chips button");
function filter(topic) {
  chips.forEach(c => c.setAttribute("aria-pressed", c.dataset.topic === topic));
  document.querySelectorAll(".diary .year").forEach(year => {
    const entries = year.querySelectorAll(".entry");
    entries.forEach(e => { e.hidden = topic && !e.dataset.topics.split(" ").includes(topic); });
    year.hidden = [...entries].every(e => e.hidden);
    let prev = null;
    entries.forEach(e => {
      if (e.hidden) return;
      const month = e.querySelector(".date").textContent;
      e.classList.toggle("repeat", month === prev);
      prev = month;
    });
  });
}
filter("");
chips.forEach(c => c.addEventListener("click", () => filter(c.dataset.topic)));
document.querySelectorAll(".lists .list").forEach(card => card.addEventListener("click", () => {
  filter(card.dataset.topic);
  document.getElementById("papers").scrollIntoView({ behavior: "smooth" });
}));

// Touch: the first tap on a selected cover shows its title, a second tap opens the paper.
if (matchMedia("(hover: none)").matches) {
  const picks = [...document.querySelectorAll(".selected")];
  picks.forEach(p => p.querySelector(".cover").addEventListener("click", e => {
    if (p.classList.contains("show")) return;
    e.preventDefault();
    picks.forEach(q => q.classList.toggle("show", q === p));
  }));
  document.addEventListener("click", e => {
    if (!e.target.closest(".selected")) picks.forEach(q => q.classList.remove("show"));
  });
}

// Tab bar: marks the tab of the section currently in view.
const tabs = [...document.querySelectorAll(".tabs a")];
function markTab() {
  const here = tabs.filter(t => document.querySelector(t.hash).getBoundingClientRect().top < innerHeight / 3).pop() || tabs[0];
  tabs.forEach(t => t === here ? t.setAttribute("aria-current", "location") : t.removeAttribute("aria-current"));
}
addEventListener("scroll", markTab, { passive: true });
markTab();
