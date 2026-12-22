// Shows how long the one-time code still works.
const line = document.querySelector("[data-expires]");
const left = line.querySelector("[data-left]");
const ends = Number(line.dataset.expires) * 1000;

function tick() {
  const seconds = Math.max(0, Math.round((ends - Date.now()) / 1000));
  if (seconds === 0) {
    clearInterval(timer);
    line.textContent = "This code no longer works. Go back and make a new one.";
    line.classList.add("error-text");
    document.querySelector(".code").textContent = "expired";
    document.querySelector(".enrol img").hidden = true;
    return;
  }
  left.textContent = `${Math.floor(seconds / 60)}:${String(seconds % 60).padStart(2, "0")} left`;
}
const timer = setInterval(tick, 1000);
tick();
