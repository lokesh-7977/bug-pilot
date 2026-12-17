"use client";
import { useState } from "react";

export default function Registration() {
  const [status, setStatus] = useState("");
  const [error, setError] = useState("");
  return (
    <main
      style={{
        maxWidth: 440,
        margin: "70px auto",
        background: "white",
        padding: 40,
        borderRadius: 12,
      }}
    >
      <small>FIELDNOTES / SYNTHETIC TEST APPLICATION</small>
      <h1>Make room for good ideas.</h1>
      <p>Create your local demo account.</p>
      <form
        noValidate
        onSubmit={(event) => {
          event.preventDefault();
          setStatus("");
          setError("");
          const data = new FormData(event.currentTarget);
          if (
            !data.get("full_name") ||
            !data.get("email") ||
            !data.get("password")
          ) {
            setError("All fields are required.");
            return;
          }
          // Intentional defect: handler omits email and password length validation.
          // No data leaves this page and no real account is created.
          setStatus(
            "Account created successfully. Welcome to the synthetic demo.",
          );
        }}
      >
        <label style={{ display: "block", marginTop: 20 }}>
          Full name
          <input style={inputStyle} name="full_name" required />
        </label>
        <label style={{ display: "block", marginTop: 20 }}>
          Email address
          <input style={inputStyle} name="email" type="email" required />
        </label>
        <label style={{ display: "block", marginTop: 20 }}>
          Password
          <input
            style={inputStyle}
            name="password"
            type="password"
            minLength={8}
            required
          />
        </label>
        <p style={{ fontSize: 12 }}>
          Use at least 8 characters for your password.
        </p>
        <button
          type="submit"
          style={{
            padding: 14,
            width: "100%",
            background: "#276448",
            color: "white",
            border: 0,
            borderRadius: 6,
          }}
        >
          Create account
        </button>
        <p role="status">{status}</p>
        <p role="alert" style={{ color: "#a84431" }}>
          {error}
        </p>
      </form>
      <small>
        Disposable local fixture. Do not enter real personal information.
      </small>
    </main>
  );
}
const inputStyle = {
  display: "block",
  width: "100%",
  boxSizing: "border-box" as const,
  padding: 12,
  marginTop: 8,
  border: "1px solid #ccd6cd",
  borderRadius: 5,
};
