export default function Layout({ children }: { children: React.ReactNode }) {
  return (
    <html lang="en">
      <body
        style={{
          background: "#eff3ed",
          fontFamily: "Georgia,serif",
          color: "#253c30",
        }}
      >
        {children}
      </body>
    </html>
  );
}
