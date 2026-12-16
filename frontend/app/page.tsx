"use client";

import { useState } from "react";
import { ArrowRight, Check, Download, Link2, ShieldCheck, Sparkles } from "lucide-react";

const API_BASE_URL = process.env.NEXT_PUBLIC_API_BASE_URL?.replace(/\/$/, "");

const tools = [
  { name: "Media link checker", description: "Identify supported platforms for public links you are allowed to access.", icon: Link2 },
  { name: "Image utilities", description: "Prepare and optimize images you have permission to use.", icon: Sparkles },
  { name: "Video utilities", description: "Explore tools for your own video files.", icon: Download },
];

type InspectResult = {
  valid: boolean;
  supported_platform: boolean;
  platform: string | null;
  status: string;
  message: string;
  content_type?: string;
  download_available?: boolean;
};

export default function Home() {
  const [url, setUrl] = useState("");
  const [notice, setNotice] = useState("");
  const [result, setResult] = useState<InspectResult | null>(null);
  const [isChecking, setIsChecking] = useState(false);

  async function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setNotice("");
    setResult(null);

    const submittedUrl = url.trim();
    if (!submittedUrl) {
      setNotice("Paste a link to get started.");
      return;
    }

    try {
      const parsed = new URL(submittedUrl);
      if (!["http:", "https:"].includes(parsed.protocol) || !parsed.hostname) {
        throw new Error("Invalid URL");
      }
    } catch {
      setNotice("Please enter a valid URL beginning with https://");
      return;
    }

    if (!API_BASE_URL) {
      setNotice("The link checker API is not connected yet. The website is live; backend hosting and its URL still need to be configured.");
      return;
    }

    setIsChecking(true);
    try {
      const response = await fetch(`${API_BASE_URL}/api/v1/inspect`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ url: submittedUrl }),
      });
      const data = await response.json();
      if (!response.ok) {
        const detail = typeof data.detail === "string" ? data.detail : "Please check the link and try again.";
        throw new Error(detail);
      }
      setResult(data as InspectResult);
    } catch (error) {
      setNotice(error instanceof Error ? error.message : "Could not reach the link checker. Please try again.");
    } finally {
      setIsChecking(false);
    }
  }

  return (
    <main>
      <header className="topbar">
        <a className="brand" href="/" aria-label="Fetchly home"><span className="brand-mark">F</span> fetchly<span className="brand-dot">.</span></a>
        <nav><a href="#tools">Tools</a><a href="#how">How it works</a><a className="nav-cta" href="#about">About Fetchly <ArrowRight size={15} /></a></nav>
      </header>

      <section className="hero">
        <div className="eyebrow"><span className="pulse" /> YOUR MEDIA TOOLKIT</div>
        <h1>Everything media.<br /><span>One simple place.</span></h1>
        <p className="hero-copy">A cleaner way to work with media you own or have permission to use. Simple tools, thoughtful design, and responsible access.</p>

        <form className="url-box" onSubmit={handleSubmit}>
          <Link2 size={20} className="input-icon" />
          <input value={url} onChange={(e) => { setUrl(e.target.value); setNotice(""); setResult(null); }} placeholder="Paste a public media link here..." aria-label="Media URL" />
          <button type="submit" disabled={isChecking}>{isChecking ? "Checking..." : "Check link"} <ArrowRight size={17} /></button>
        </form>
        {notice && <p className="notice" role="status">{notice}</p>}
        {result && (
          <div className="notice" role="status">
            <strong>{result.platform ? `${result.platform} link` : "Link checked"}</strong>
            {result.content_type && result.content_type !== "unknown" && (
              <p>Detected type: <strong>{result.content_type.replaceAll("_", " ")}</strong></p>
            )}
            <p>{result.message}</p>
            {result.download_available === false && result.supported_platform && (
              <p>Download status: Not available yet. This checker currently identifies links only.</p>
            )}
          </div>
        )}
        <div className="trust-note"><ShieldCheck size={16} /> Use only content you own or are authorized to access.</div>
      </section>

      <section className="tools-section" id="tools">
        <div className="section-heading"><div><span className="section-kicker">BUILT FOR EVERYDAY CREATORS</span><h2>Useful tools. No clutter.</h2></div><span className="coming-soon">MORE TOOLS COMING</span></div>
        <div className="tool-grid">
          {tools.map((tool) => { const Icon = tool.icon; return <article className="tool-card" key={tool.name}><div className="tool-icon"><Icon size={21} /></div><h3>{tool.name}</h3><p>{tool.description}</p><span className="tool-link">Explore tool <ArrowRight size={15} /></span></article>; })}
        </div>
      </section>

      <section className="how-section" id="how">
        <div className="how-icon"><Check size={23} /></div>
        <div><span className="section-kicker">SIMPLE BY DESIGN</span><h2>Made to keep things easy.</h2><p>Paste a supported link to identify its platform. Fetchly will never ask you to bypass private access or platform restrictions.</p></div>
      </section>

      <footer id="about"><a className="brand footer-brand" href="/"><span className="brand-mark">F</span> fetchly<span className="brand-dot">.</span></a><span>All Your Media. One Place.</span><a href="mailto:hello@fetchly.in">Contact</a><span className="copyright">© {new Date().getFullYear()} Fetchly</span></footer>
    </main>
  );
}
