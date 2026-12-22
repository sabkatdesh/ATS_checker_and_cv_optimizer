// Kept per person: a shared phone must not hand one person's (possibly paid) pick to the next.
const key = (userId: string) => `cv_template:${userId}`;

export function loadTemplate(userId: string) {
  try {
    return localStorage.getItem(key(userId));
  } catch {
    return null;
  }
}

export function saveTemplate(userId: string, id: string) {
  try {
    localStorage.setItem(key(userId), id);
  } catch {
    // Storage is blocked: the choice lasts until reload.
  }
}
