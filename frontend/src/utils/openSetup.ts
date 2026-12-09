import { desktop, isDesktop } from "../desktop";

/**
 * Open AI setup in the right shell: the dedicated desktop setup window, or
 * the browser-accessible /setup route (which works fully in a browser tab -
 * only its frameless title bar is desktop-only).
 */
export async function openSetup(navigate: (path: string) => void): Promise<void> {
  if (!isDesktop) {
    navigate("/setup");
    return;
  }
  await desktop.runSetup();
}
