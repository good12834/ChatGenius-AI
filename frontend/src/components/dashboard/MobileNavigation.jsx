import { useEffect, useRef } from "react";
import Sidebar from "./Sidebar";

export default function MobileNavigation({ open, onClose }) {
  const dialogRef = useRef(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      try {
        dialog.showModal();
      } catch {
        // Ignore browsers that cannot open the dialog in this state.
      }
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  return (
    <dialog
      ref={dialogRef}
      aria-label="Navigation"
      onCancel={(event) => {
        event.preventDefault();
        onClose?.();
      }}
      onClick={(event) => {
        if (event.target === dialogRef.current) onClose?.();
      }}
      className="m-0 ml-0 h-dvh max-h-none w-[min(88vw,320px)] max-w-none overflow-hidden border-0 border-r border-dash-border bg-dash-sidebar p-0 text-dash-text backdrop:bg-black/60 backdrop:backdrop-blur-sm"
    >
      <Sidebar
        variant="mobile"
        collapsed={false}
        onClose={onClose}
        onNavigate={onClose}
        className="flex h-full w-full"
      />
    </dialog>
  );
}
