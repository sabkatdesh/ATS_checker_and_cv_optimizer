import { clsx, type ClassValue } from 'clsx';

/** Joins class names. To override a component's own class, end the utility with "!". */
export const cn = (...inputs: ClassValue[]) => clsx(inputs);
