/// <reference types="vite/client" />

interface ImportMetaEnv {
  /** "1" when `bull stack run dev` starts Vite for the prototype: wire every module's mocks. */
  readonly VITE_BULL_MOCKS?: string;
}
