# Changelog

## R5 — 2026-12-02

- Prevent startup placement from automatically activating app Spaces while the startup policy is active.
- Preserve the leftmost desktop and the ordinary post-startup placement path.
- End the startup policy after detected new input, session lock, or the startup deadline.
- Avoid recovery during active workspace animation; keep recovery one-time.
- Validate compatible source and settings before patching; retain rollback backups.
- Author reported the sign-out/sign-in workspace jump fixed. Full hardware and cosmetic regression testing has not been completed.

## R2

- Maintain a permanent leftmost desktop while retaining native gestures.

## R1

- Recover compatible ScreenToSpace integration and global Alt+Tab settings.
