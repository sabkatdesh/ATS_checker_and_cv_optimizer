const KEY = 'cv_template';

export function loadTemplate() {
  try {
    return localStorage.getItem(KEY) || 'classic';
  } catch {
    return 'classic';
  }
}

export function saveTemplate(id: string) {
  try {
    localStorage.setItem(KEY, id);
  } catch {
    // Storage is blocked: the choice lasts until reload.
  }
}
