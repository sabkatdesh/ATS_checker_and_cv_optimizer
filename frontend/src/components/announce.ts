import { createContext, useContext } from 'react';

export type Urgency = 'polite' | 'assertive';
export const AnnounceContext = createContext<(text: string, urgency?: Urgency) => void>(() => {});
export const useAnnounce = () => useContext(AnnounceContext);
