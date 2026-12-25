import React from "react";

export interface SidebarProps {
  activeSection: string;
  onNavigate: (id: string) => void;
}

const NAV_ITEMS = [
  { id: "monitoring", label: "Monitoring", mobileLabel: "Monitoring" },
  { id: "klasifikasi", label: "Klasifikasi Wilayah", mobileLabel: "Wilayah" },
  { id: "distribusi-tren", label: "Distribusi & Tren", mobileLabel: "Tren" },
  { id: "tentang-data", label: "Tentang Data", mobileLabel: "Tentang" },
] as const;

const NavIcon: React.FC<{ id: (typeof NAV_ITEMS)[number]["id"] }> = ({ id }) => {
  switch (id) {
    case "monitoring":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <circle cx="12" cy="12" r="3" stroke="currentColor" strokeWidth="1.9" />
          <circle cx="12" cy="12" r="7.5" stroke="currentColor" strokeWidth="1.5" strokeDasharray="3 2.5" />
          <path d="M12 2.5V5M12 19V21.5M2.5 12H5M19 12H21.5" stroke="currentColor" strokeWidth="1.7" strokeLinecap="round" />
        </svg>
      );
    case "klasifikasi":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M4 6.5L9.5 4.5L14.5 6.5L20 4.5V17.5L14.5 19.5L9.5 17.5L4 19.5V6.5Z" stroke="currentColor" strokeWidth="1.8" strokeLinejoin="round" />
          <path d="M9.5 4.5V17.5M14.5 6.5V19.5" stroke="currentColor" strokeWidth="1.6" />
        </svg>
      );
    case "distribusi-tren":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <path d="M4 19.5H20" stroke="currentColor" strokeWidth="1.8" strokeLinecap="round" />
          <rect x="6" y="12" width="3" height="7.5" rx="0.8" stroke="currentColor" strokeWidth="1.7" />
          <rect x="11" y="8" width="3" height="11.5" rx="0.8" stroke="currentColor" strokeWidth="1.7" />
          <rect x="16" y="5" width="3" height="14.5" rx="0.8" stroke="currentColor" strokeWidth="1.7" />
        </svg>
      );
    case "tentang-data":
      return (
        <svg width="20" height="20" viewBox="0 0 24 24" fill="none" aria-hidden="true">
          <circle cx="12" cy="12" r="9" stroke="currentColor" strokeWidth="1.8" />
          <path d="M12 10.5V16" stroke="currentColor" strokeWidth="1.9" strokeLinecap="round" />
          <circle cx="12" cy="7.5" r="1" fill="currentColor" />
        </svg>
      );
  }
};

export const Sidebar: React.FC<SidebarProps> = ({ activeSection, onNavigate }) => {
  return (
    <>
      <aside className="sidebar" aria-label="Navigasi utama">
        <div className="brand">
          <span className="brand-mark" title="Placeholder [LOGO] gelombang seismik">
            <svg width="22" height="22" viewBox="0 0 24 24" fill="none" aria-hidden="true">
              <polyline
                points="2,13 6,13 8.5,6 11.5,19 14.5,9 17,14 22,14"
                stroke="#FFFFFF"
                strokeWidth="2"
                strokeLinecap="round"
                strokeLinejoin="round"
              />
            </svg>
          </span>
          <div>
            <span className="brand-title">Magnitara</span>
            <span className="brand-sub">Katalog Gempa Nusantara</span>
          </div>
        </div>

        <nav className="sidebar-nav" aria-label="Bagian halaman">
          <span className="sidebar-group-label">Bagian</span>
          {NAV_ITEMS.map((item) => {
            const isActive = activeSection === item.id;
            return (
              <a
                key={item.id}
                href={`#${item.id}`}
                className={`sidebar-link${isActive ? " is-active" : ""}`}
                aria-current={isActive ? "location" : undefined}
                onClick={() => onNavigate(item.id)}
              >
                {item.label}
              </a>
            );
          })}
        </nav>

        <div className="sidebar-foot">
          <div>Sumber: USGS FDSN &amp; Feed</div>
          <div>Peta: Natural Earth 1:10m (Public Domain)</div>
          <div>Publik, read-only</div>
        </div>
      </aside>

      <nav className="mobile-bottom-nav" aria-label="Tab navigasi mobile">
        {NAV_ITEMS.map((item) => {
          const isActive = activeSection === item.id;
          return (
            <a
              key={`tab-${item.id}`}
              href={`#${item.id}`}
              className={`mobile-tab-link${isActive ? " is-active" : ""}`}
              aria-current={isActive ? "location" : undefined}
              onClick={() => onNavigate(item.id)}
            >
              <NavIcon id={item.id} />
              <span className="mobile-tab-label">{item.mobileLabel}</span>
            </a>
          );
        })}
      </nav>
    </>
  );
};
