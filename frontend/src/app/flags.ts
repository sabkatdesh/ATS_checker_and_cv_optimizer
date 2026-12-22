import { createContext, useContext } from 'react';

export const DEFAULT_FLAGS = { jobs_hub: false, tracker: false, share_links: false, docx_export: false };
export type Flags = typeof DEFAULT_FLAGS;
export type FlagName = keyof Flags;

export const FlagsContext = createContext<Flags>(DEFAULT_FLAGS);
export const useFlag = (name: FlagName) => useContext(FlagsContext)[name];
