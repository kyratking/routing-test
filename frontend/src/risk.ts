import type { Risk } from './types';

// Index is the contract's risk int.
export const LEVELS = [
  { label: 'Low', color: '#2e9e44' },
  { label: 'Moderate', color: '#f2c418' },
  { label: 'High', color: '#f2801b' },
  { label: 'Severe', color: '#d7261e' },
  { label: 'No travel', color: '#4a1660' },
];
export const UNKNOWN = { label: 'No forecast', color: '#9a9a9a' };

export const level = (risk: Risk) => (risk == null ? UNKNOWN : LEVELS[risk]);
