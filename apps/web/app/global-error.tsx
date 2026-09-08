"use client";

/**
 * Last-resort boundary for errors thrown in the root layout. It must render a
 * complete document of its own.
 */
export default function GlobalError({
  error,
  reset,
}: {
  error: Error & { digest?: string };
  reset: () => void;
}) {
  return (
    <html lang="en">
      <body
        style={{
          fontFamily: "system-ui, sans-serif",
          margin: 0,
          padding: "2rem",
          lineHeight: 1.6,
        }}
      >
        <main>
          <h1 style={{ fontSize: "1.25rem" }}>
            The Purple Setup Scanner could not start
          </h1>
          <p>
            {error.message || "An unexpected error occurred."} Reload the page,
            and check that the scanner service is running.
          </p>
          <button
            type="button"
            onClick={reset}
            style={{
              padding: "0.5rem 1rem",
              borderRadius: "0.375rem",
              border: "1px solid currentColor",
              background: "transparent",
              cursor: "pointer",
            }}
          >
            Try again
          </button>
        </main>
      </body>
    </html>
  );
}
