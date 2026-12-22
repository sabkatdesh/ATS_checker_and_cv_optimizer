// Sets a forced theme before the first paint, so there is no flash.
try {
  var choice = localStorage.getItem('cvo.theme');
  if (choice === 'light' || choice === 'dark') document.documentElement.dataset.theme = choice;
} catch {
  // Storage is blocked: follow the system.
}
