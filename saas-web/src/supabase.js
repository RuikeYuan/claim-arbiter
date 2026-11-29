import { createClient } from '@supabase/supabase-js';

const SUPABASE_URL = import.meta.env.VITE_SUPABASE_URL || localStorage.getItem('CLAIM_ARBITER_SB_URL') || '';
const SUPABASE_ANON_KEY = import.meta.env.VITE_SUPABASE_ANON_KEY || localStorage.getItem('CLAIM_ARBITER_SB_KEY') || '';

export const isConfigured = Boolean(SUPABASE_URL && SUPABASE_ANON_KEY);

export const supabase = isConfigured
  ? createClient(SUPABASE_URL, SUPABASE_ANON_KEY)
  : null;

export function configureSupabase(url, key) {
  localStorage.setItem('CLAIM_ARBITER_SB_URL', url.trim());
  localStorage.setItem('CLAIM_ARBITER_SB_KEY', key.trim());
  window.location.reload();
}

export function clearSupabaseConfig() {
  localStorage.removeItem('CLAIM_ARBITER_SB_URL');
  localStorage.removeItem('CLAIM_ARBITER_SB_KEY');
  window.location.reload();
}
