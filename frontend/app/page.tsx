"use client";

import { useState } from "react";
import { ArrowRight, Check, CircleHelp, Download, Link2, ShieldCheck, Sparkles } from "lucide-react";

const tools = [
  { name: "Media link checker", description: "Check whether a media link is publicly accessible.", icon: Link2 },
  { name: "Image utilities", description: "Prepare and optimize images you have permission to use.", icon: Sparkles },
  { name: "Video utilities", description: "Explore tools for your own video files.", icon: Download },
];

export default function Home() {
  const [url, setUrl] = useState("");
  const [notice, setNotice] = useState("");

  function handleSubmit(event: React.FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!url.trim()) {
      setNotice("Paste a link to get started.");
      return;
    }
    try {
      const parsed = new URL(url.trim());
      if (!["http:", "https:"].includes(parsed.protocol)) throw new Error("Invalid protocol");
      setNotice("The interface is ready. Supported, permitted link processing will be added in a later release.");
    } catch {
      setNotice("Please enter a valid URL beginning with https://");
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
          <input value={url} onChange={(e) => { setUrl(e.target.value); setNotice(""); }} placeholder="Paste a public media link here..." aria-label="Media URL" />
          <button type="submit">Check link <ArrowRight size={17} /></button>
        </form>
        {notice && <p className="notice" role="status">{notice}</p>}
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
        <div><span className="section-kicker">SIMPLE BY DESIGN</span><h2>Made to keep things easy.</h2><p>Paste a supported link, check access, and use the tools available for that content. Fetchly will never ask you to bypass private access or platform restrictions.</p></div>
      </section>

      <footer id="about"><a className="brand footer-brand" href="/"><span className="brand-mark">F</span> fetchly<span className="brand-dot">.</span></a><span>All Your Media. One Place.</span><a href="mailto:hello@fetchly.in">Contact</a><span className="copyright">© {new Date().getFullYear()} Fetchly</span></footer>
    </main>
  );
}
