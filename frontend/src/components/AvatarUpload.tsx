/**
 * Module: AvatarUpload.tsx
 * Project: TeyvatCore
 * Description: Display and upload the authenticated employee's profile picture.
 * Revision History:
 *   2026-11-10 | Initial creation | Add profile picture upload | Eugene Cortes
 *   2026-11-10 | Enhancement | Make avatar circle the upload button | Eugene Cortes
 */

import { useEffect, useRef, useState, type ChangeEvent } from "react";
import { authFetch, SessionExpiredError } from "../api/authFetch";

const MAX_BYTES = 5 * 1024 * 1024;
const ACCEPTED_TYPES = ["image/jpeg", "image/png", "image/webp"];

interface EmployeeFile {
  id: number;
  kind: string;
}

interface AvatarUploadProps {
  fullName: string;
}

function AvatarUpload({ fullName }: AvatarUploadProps) {
  const [avatarUrl, setAvatarUrl] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  const [uploading, setUploading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const inputRef = useRef<HTMLInputElement>(null);

  // [START] AVATAR-001: Load the existing avatar
  useEffect(() => {
    const controller = new AbortController();

    async function loadAvatar() {
      try {
        const listResponse = await authFetch("/employees/me/files", {
          signal: controller.signal,
        });

        if (!listResponse.ok) {
          throw new Error("Unable to load profile picture.");
        }

        const files: EmployeeFile[] = await listResponse.json();
        const avatar = files.find((file) => file.kind === "avatar");

        if (!avatar) return;

        const imageResponse = await authFetch(
          `/employees/me/files/${avatar.id}`,
          { signal: controller.signal },
        );

        if (!imageResponse.ok) {
          throw new Error("Unable to load profile picture.");
        }

        const blob = await imageResponse.blob();

        if (controller.signal.aborted) return;

        setAvatarUrl(URL.createObjectURL(blob));
      } catch (err) {
        if (controller.signal.aborted || err instanceof SessionExpiredError) {
          return;
        }

        setError(
          err instanceof Error ? err.message : "An unexpected error occurred.",
        );
      } finally {
        if (!controller.signal.aborted) {
          setLoading(false);
        }
      }
    }

    loadAvatar();

    return () => controller.abort();
  }, []);
  // [END] AVATAR-001

  // [START] AVATAR-002: Release old image URLs
  useEffect(() => {
    return () => {
      if (avatarUrl) URL.revokeObjectURL(avatarUrl);
    };
  }, [avatarUrl]);
  // [END] AVATAR-002

  // [START] AVATAR-003: Upload a new avatar
  async function handleFileChange(event: ChangeEvent<HTMLInputElement>) {
    const file = event.target.files?.[0];
    event.target.value = ""; // allow choosing the same file again

    if (!file) return;

    setError(null);

    if (!ACCEPTED_TYPES.includes(file.type)) {
      setError("Please choose a JPEG, PNG, or WebP image.");
      return;
    }

    if (file.size > MAX_BYTES) {
      setError("Image must be 5 MB or smaller.");
      return;
    }

    setUploading(true);

    try {
      const formData = new FormData();
      formData.append("kind", "avatar");
      formData.append("file", file);

      // Do not set Content-Type; the browser adds the multipart boundary.
      const response = await authFetch("/employees/me/files", {
        method: "POST",
        body: formData,
      });

      if (!response.ok) {
        const body = await response.json().catch(() => null);
        throw new Error(
          typeof body?.detail === "string"
            ? body.detail
            : "Unable to upload profile picture.",
        );
      }

      setAvatarUrl(URL.createObjectURL(file));
    } catch (err) {
      if (err instanceof SessionExpiredError) return;

      setError(
        err instanceof Error ? err.message : "An unexpected error occurred.",
      );
    } finally {
      setUploading(false);
    }
  }
  // [END] AVATAR-003

  // [START] AVATAR-004: Render clickable avatar circle
  return (
    <div className="avatar-upload">
      <button
        type="button"
        className="avatar-circle"
        aria-label={avatarUrl ? "Change profile picture" : "Upload profile picture"}
        disabled={loading || uploading}
        onClick={() => inputRef.current?.click()}
      >
        {avatarUrl ? (
          <img src={avatarUrl} alt={`${fullName}'s profile picture`} />
        ) : (
          <span className="avatar-initial">
            {fullName.charAt(0).toUpperCase()}
          </span>
        )}

        <span
          className={`avatar-overlay${uploading ? " avatar-overlay-visible" : ""}`}
          aria-hidden="true"
        >
          {uploading ? "Saving..." : avatarUrl ? "Change" : "Upload"}
        </span>
      </button>

      <input
        ref={inputRef}
        type="file"
        accept="image/jpeg,image/png,image/webp"
        hidden
        onChange={handleFileChange}
      />

      {error && (
        <p role="alert" className="avatar-upload-error">
          {error}
        </p>
      )}
    </div>
  );
  // [END] AVATAR-004
}

export default AvatarUpload;