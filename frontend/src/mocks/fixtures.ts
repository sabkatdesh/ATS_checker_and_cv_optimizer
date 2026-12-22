// Synthetic data only.
export const sampleProfile = {
  full_name: 'Nusrat Jahan',
  email: 'nusrat@example.test',
  phone: '+8801700000000',
  location: 'Dhaka',
  linkedin: '', github: '', portfolio: '',
  summary: 'Relationship manager with five years in SME banking.',
  domain: 'finance',
  preferred_template: 'classic',
  accent_color: '#2b0f16',
  bangla_mode: false,
  skills: { hard_skills: ['Credit analysis', 'SME lending', 'KYC'], tools: [], frameworks: [], cloud_platforms: [], soft_skills: ['Negotiation'] },
  experience: [{ job_title: 'Relationship Manager', company: 'Example Bank', start_date: '2021', end_date: 'Present', responsibilities: ['Handled SME customers'], achievements: [] }],
  education: [{ degree: 'BBA', field_of_study: 'Finance', institution: 'Example University', graduation_year: '2020' }],
  certifications: [], projects: [], licenses: [], publications: [], awards: [],
};

export const bengaliProfile = {
  ...sampleProfile,
  full_name: 'মোসাম্মৎ নুসরাত জাহান চৌধুরী উন্নয়ন কর্মকর্তা',
  summary: 'গ্রাহকদের সেবা ও এসএমই ঋণ পরিচালনা করেছি। Senior Officer, Relationship Management.',
};

export const templates = [
  ['classic', 'Classic', 'One column, safe for every screening system', 'free'],
  ['modern', 'Modern', 'Accent header with clear sections', 'free'],
  ['minimal', 'Minimal', 'Quiet type and plenty of space', 'free'],
  ['executive', 'Executive', 'For senior and management roles', 'premium'],
  ['creative', 'Creative', 'A side column for design and media', 'premium'],
  ['academic', 'Academic', 'Room for publications and teaching', 'premium'],
].map(([id, name, description, tier]) => ({ id: id!, name: name!, description: description!, tier: tier!, ats_safe: true, columns: 1, photo: false, recommended_domains: [] }));

export const sampleJd =
  'Senior Relationship Manager for SME and retail banking. Manage a loan portfolio, complete KYC and prepare credit files.';

/** What POST /profile/import-cv hands back: the CV schema, not the profile's own shape. */
export const importedCv = {
  domain: 'general',
  meta: { full_name: 'Imported Person', email: 'imported@example.test', phone: '+880 1700 000000', location: 'Dhaka', linkedin: null, optional_links: { GitHub: 'github.com/imported' } },
  professional_summary: 'Ten years in retail banking.',
  skills: { hard_skills: ['Credit analysis'], soft_skills: [], tools: [], frameworks: [], cloud_platforms: [] },
  work_experience: [{ job_title: 'Officer', company_name: 'Padma Bank', start_date: '2019-01-01', end_date: null, responsibilities: ['Managed a loan book'], achievements: [] }],
  education: [{ degree: 'BBA', institution: 'University of Dhaka', graduation_year: 2016 }],
  languages: [{ language: 'Bangla', proficiency: 'Native' }],
};
