import React, { useState, useEffect, useRef } from 'react';
import { useLocation, useNavigate } from 'react-router-dom';
import { Menu, Search, Settings, ChevronDown, Command, LogOut } from 'lucide-react';
import { CommandPalette } from '../common/CommandPalette';
import { useToast } from '../../context/ToastContext';
import { useAuth } from '../../contexts/AuthContext';

interface HeaderProps {
  onOpenMobileNav: () => void;
  isSidebarCollapsed: boolean;
  onToggleSidebarCollapse: () => void;
}

const ROUTE_TITLES: Record<string, string> = {
  '/dashboard': 'Dashboard',
  '/papers': 'Research Library',
  '/upload': 'Upload Papers',
  '/summarizer': 'Paper Summarizer',
  '/literature-review': 'Literature Review Studio',
  '/assistant': 'Research Mentor',
  '/settings': 'Settings',
  '/diagnostics': 'Developer Diagnostics',
};

export const Header: React.FC<HeaderProps> = ({ onOpenMobileNav }) => {
  const location = useLocation();
  const navigate = useNavigate();
  const { showToast } = useToast();
  const { currentUser, signOut } = useAuth();

  const [commandPaletteOpen, setCommandPaletteOpen] = useState(false);
  const [profileDropdownOpen, setProfileDropdownOpen] = useState(false);
  const dropdownRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    const handleKeyDown = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault();
        setCommandPaletteOpen((prev) => !prev);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, []);

  useEffect(() => {
    const handleClickOutside = (e: MouseEvent) => {
      if (dropdownRef.current && !dropdownRef.current.contains(e.target as Node)) {
        setProfileDropdownOpen(false);
      }
    };
    if (profileDropdownOpen) {
      document.addEventListener('mousedown', handleClickOutside);
    }
    return () => document.removeEventListener('mousedown', handleClickOutside);
  }, [profileDropdownOpen]);

  const getBreadcrumb = () => {
    const path = location.pathname;
    if (path === '/') return 'Dashboard';
    const match = Object.entries(ROUTE_TITLES).find(([prefix]) => path.startsWith(prefix));
    return match ? match[1] : 'Workspace';
  };

  const userInitials = currentUser?.displayName
    ? currentUser.displayName
        .split(' ')
        .map((part) => part[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : currentUser?.email?.slice(0, 2).toUpperCase() || 'RP';

  const handleSignOut = async () => {
    setProfileDropdownOpen(false);
    try {
      await signOut();
      showToast('Signed out of PaperPilot', 'info');
      navigate('/login');
    } catch (error) {
      console.error('Sign-out error:', error);
      showToast('Error signing out', 'error');
    }
  };

  return (
    <>
      <header className="sticky top-0 z-30 h-16 w-full bg-white/95 backdrop-blur-md border-b border-[#E3E7ED] px-4 sm:px-6 lg:px-8 flex items-center justify-between gap-4">
        <div className="flex items-center gap-3 min-w-0">
          <button
            type="button"
            onClick={onOpenMobileNav}
            className="p-1.5 rounded-lg text-[#35415A] hover:text-[#202735] hover:bg-[#F5F6F8] lg:hidden"
            aria-label="Open navigation menu"
          >
            <Menu className="w-5 h-5" />
          </button>

          <nav aria-label="Breadcrumb" className="flex items-center gap-2 text-xs min-w-0">
            <span className="text-[#737D8C] font-medium hidden sm:inline">PaperPilot</span>
            <span className="text-[#CBD2DC] hidden sm:inline">/</span>
            <span className="text-[#202735] font-semibold truncate">{getBreadcrumb()}</span>
          </nav>
        </div>

        <div className="hidden md:flex items-center max-w-md w-full mx-4">
          <button
            type="button"
            onClick={() => setCommandPaletteOpen(true)}
            className="w-full flex items-center justify-between bg-[#F5F6F8] hover:bg-[#EEF0F4] border border-[#E3E7ED] hover:border-[#35415A]/30 rounded-lg px-3 py-1.5 text-xs text-[#737D8C] hover:text-[#202735] transition-all group cursor-pointer"
          >
            <div className="flex items-center gap-2.5">
              <Search className="w-3.5 h-3.5 text-[#737D8C] group-hover:text-[#35415A] transition-colors" />
              <span>Search workspace or jump to page…</span>
            </div>
            <kbd className="flex items-center gap-0.5 font-mono text-[10px] text-[#35415A] bg-white border border-[#E3E7ED] px-1.5 py-0.5 rounded">
              <Command className="w-2.5 h-2.5 inline" />
              <span>K</span>
            </kbd>
          </button>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={() => setCommandPaletteOpen(true)}
            className="md:hidden p-2 rounded-lg text-[#35415A] hover:text-[#202735] hover:bg-[#F5F6F8]"
            aria-label="Open quick navigation"
          >
            <Search className="w-4 h-4" />
          </button>

          <div className="relative" ref={dropdownRef}>
            <button
              type="button"
              onClick={() => setProfileDropdownOpen((prev) => !prev)}
              aria-label="User profile menu"
              className="flex items-center gap-2 p-1 pl-1.5 pr-2.5 rounded-lg bg-[#F5F6F8] hover:bg-[#EEF0F4] border border-[#E3E7ED] text-xs text-[#202735] transition-colors cursor-pointer"
            >
              {currentUser?.photoURL ? (
                <img
                  src={currentUser.photoURL}
                  alt={currentUser.displayName || 'Profile'}
                  className="w-6 h-6 rounded-full object-cover border border-[#E3E7ED]"
                  referrerPolicy="no-referrer"
                />
              ) : (
                <div className="w-6 h-6 rounded-full bg-[#B6D894] text-[#202735] font-semibold flex items-center justify-center text-[10px]">
                  {userInitials}
                </div>
              )}
              <span className="hidden sm:inline font-medium max-w-[8rem] truncate">
                {currentUser?.displayName?.split(' ')[0] || 'Researcher'}
              </span>
              <ChevronDown className="w-3.5 h-3.5 text-[#737D8C]" />
            </button>

            {profileDropdownOpen && (
              <div className="absolute right-0 mt-2 w-64 bg-white border border-[#E3E7ED] rounded-xl shadow-elevated p-1.5 text-xs z-50 pp-modal-in">
                <div className="p-2.5 border-b border-[#E3E7ED]">
                  <div className="flex items-center gap-2.5 mb-1.5">
                    {currentUser?.photoURL ? (
                      <img
                        src={currentUser.photoURL}
                        alt={currentUser.displayName || 'User'}
                        className="w-9 h-9 rounded-full object-cover border border-[#E3E7ED] shrink-0"
                        referrerPolicy="no-referrer"
                      />
                    ) : (
                      <div className="w-9 h-9 rounded-full bg-[#B6D894] text-[#202735] font-semibold flex items-center justify-center text-xs shrink-0">
                        {userInitials}
                      </div>
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="font-semibold text-[#202735] truncate">
                        {currentUser?.displayName || 'Researcher'}
                      </div>
                      <div className="text-[11px] text-[#737D8C] truncate">
                        {currentUser?.email || 'Academic Researcher'}
                      </div>
                    </div>
                  </div>
                  <div className="text-[10px] text-[#35415A] flex items-center gap-1.5 font-mono">
                    <span className="w-1.5 h-1.5 rounded-full bg-[#3E6B47] inline-block" />
                    Google Account Verified
                  </div>
                </div>

                <div className="py-1">
                  <button
                    type="button"
                    onClick={() => {
                      setProfileDropdownOpen(false);
                      setCommandPaletteOpen(true);
                    }}
                    className="w-full flex items-center justify-between px-2.5 py-1.5 rounded-lg text-[#202735] hover:bg-[#F5F6F8] transition-colors text-left"
                  >
                    <span>Quick Jump</span>
                    <kbd className="font-mono text-[10px] text-[#737D8C]">⌘K</kbd>
                  </button>
                  <button
                    type="button"
                    onClick={() => {
                      setProfileDropdownOpen(false);
                      navigate('/settings');
                    }}
                    className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[#202735] hover:bg-[#F5F6F8] transition-colors text-left"
                  >
                    <Settings className="w-3.5 h-3.5 text-[#737D8C]" />
                    <span>Settings</span>
                  </button>
                </div>

                <div className="pt-1 border-t border-[#E3E7ED]">
                  <button
                    type="button"
                    id="header-signout-button"
                    onClick={handleSignOut}
                    className="w-full flex items-center gap-2 px-2.5 py-1.5 rounded-lg text-[#9B3B42] hover:bg-[#FDF2F3] transition-colors text-left text-xs font-medium cursor-pointer"
                  >
                    <LogOut className="w-3.5 h-3.5" />
                    <span>Sign out</span>
                  </button>
                </div>
              </div>
            )}
          </div>
        </div>
      </header>

      <CommandPalette isOpen={commandPaletteOpen} onClose={() => setCommandPaletteOpen(false)} />
    </>
  );
};
