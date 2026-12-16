import React from 'react';
import { NavLink, useLocation } from 'react-router-dom';
import {
  LayoutDashboard,
  FileText,
  Upload,
  Sparkles,
  BookOpen,
  Bot,
  Settings,
  PanelLeftClose,
  PanelLeft,
  LogOut,
  Feather,
} from 'lucide-react';
import { cn } from '../../lib/utils';
import { useAuth } from '../../contexts/AuthContext';
import { useLibrary } from '../../contexts/LibraryContext';

interface SidebarProps {
  isOpen: boolean;
  onCloseMobile?: () => void;
  isCollapsed: boolean;
  onToggleCollapse: () => void;
}

export const Sidebar: React.FC<SidebarProps> = ({
  isOpen,
  onCloseMobile,
  isCollapsed,
  onToggleCollapse,
}) => {
  const location = useLocation();
  const { currentUser, signOut } = useAuth();
  const { count } = useLibrary();

  const userInitials = currentUser?.displayName
    ? currentUser.displayName
        .split(' ')
        .map((part) => part[0])
        .join('')
        .toUpperCase()
        .slice(0, 2)
    : currentUser?.email?.slice(0, 2).toUpperCase() || 'RP';

  const navItems = [
    { name: 'Dashboard', path: '/dashboard', icon: LayoutDashboard, badge: null },
    { name: 'Research Library', path: '/papers', icon: FileText, badge: count !== null ? String(count) : null },
    { name: 'Upload Papers', path: '/upload', icon: Upload, badge: null },
    { name: 'Summarizer', path: '/summarizer', icon: Sparkles, badge: null },
    { name: 'Literature Review Studio', path: '/literature-review', icon: BookOpen, badge: null },
    { name: 'Research Mentor', path: '/assistant', icon: Bot, badge: null },
  ];

  const isActiveRoute = (path: string) => {
    if (path === '/dashboard' && (location.pathname === '/' || location.pathname === '/dashboard')) {
      return true;
    }
    return location.pathname.startsWith(path);
  };

  return (
    <>
      {isOpen && (
        <div
          className="fixed inset-0 z-40 bg-[#202735]/50 lg:hidden backdrop-blur-xs transition-opacity"
          onClick={onCloseMobile}
        />
      )}

      <aside
        className={cn(
          'fixed top-0 bottom-0 left-0 z-40 flex flex-col bg-[#202735] border-r border-[#35415A] transition-all duration-200 ease-in-out',
          isCollapsed ? 'lg:w-[4.25rem]' : 'lg:w-64',
          isOpen ? 'translate-x-0 w-64' : '-translate-x-full lg:translate-x-0',
        )}
      >
        {/* Brand Header */}
        <div className="h-16 px-4 flex items-center justify-between border-b border-[#35415A]">
          <NavLink
            to="/dashboard"
            onClick={onCloseMobile}
            className="flex items-center gap-2.5 group overflow-hidden"
          >
            <div className="w-8 h-8 rounded-lg bg-[#B6D894] flex items-center justify-center text-[#202735] group-hover:bg-[#E0F8C7] transition-colors shrink-0">
              <Feather className="w-4 h-4" />
            </div>
            {!isCollapsed && (
              <div className="min-w-0">
                <span className="font-semibold text-white tracking-tight text-sm block truncate">
                  PaperPilot
                </span>
                <span className="text-[11px] text-[#A9B4C6] block leading-tight truncate">
                  Research Workspace
                </span>
              </div>
            )}
          </NavLink>

          <button
            type="button"
            onClick={onToggleCollapse}
            className="hidden lg:flex p-1.5 rounded-md text-[#A9B4C6] hover:text-white hover:bg-[#35415A] transition-colors"
            title={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
            aria-label={isCollapsed ? 'Expand sidebar' : 'Collapse sidebar'}
          >
            {isCollapsed ? <PanelLeft className="w-4 h-4" /> : <PanelLeftClose className="w-4 h-4" />}
          </button>
        </div>

        {/* Navigation */}
        <nav aria-label="Primary" className="flex-1 px-2.5 py-3.5 space-y-1 overflow-y-auto">
          {!isCollapsed && (
            <div className="px-2.5 pb-1.5 text-[10px] font-mono uppercase tracking-wider text-[#909CB0] font-semibold">
              Workspace
            </div>
          )}

          {navItems.map((item) => {
            const active = isActiveRoute(item.path);
            const Icon = item.icon;
            return (
              <NavLink
                key={item.path}
                to={item.path}
                onClick={onCloseMobile}
                title={isCollapsed ? item.name : undefined}
                className={cn(
                  'flex items-center px-2.5 py-2 rounded-lg text-[13px] font-medium transition-all duration-150 group border',
                  isCollapsed ? 'justify-center' : 'justify-between',
                  active
                    ? 'bg-[#35415A] text-white border-[#B6D894]/45 shadow-xs'
                    : 'text-[#C6CEDB] hover:text-white hover:bg-[#35415A]/55 border-transparent',
                )}
              >
                <div className="flex items-center gap-2.5 min-w-0">
                  <Icon
                    className={cn(
                      'w-4 h-4 shrink-0 transition-colors',
                      active ? 'text-[#B6D894]' : 'text-[#9BA6B8] group-hover:text-[#E0F8C7]',
                    )}
                  />
                  {!isCollapsed && <span className="truncate">{item.name}</span>}
                </div>

                {!isCollapsed && item.badge && (
                  <span
                    className={cn(
                      'text-[11px] px-1.5 py-0.5 rounded font-mono tabular-nums shrink-0 font-semibold',
                      active
                        ? 'bg-[#E0F8C7] text-[#202735]'
                        : 'bg-[#35415A] text-[#E0F8C7]',
                    )}
                  >
                    {item.badge}
                  </span>
                )}
              </NavLink>
            );
          })}

          <div className="pt-3 pb-1">
            <div className="h-px bg-[#35415A] mx-1" />
          </div>

          <NavLink
            to="/settings"
            onClick={onCloseMobile}
            title={isCollapsed ? 'Settings' : undefined}
            className={cn(
              'flex items-center px-2.5 py-2 rounded-lg text-[13px] font-medium transition-all duration-150 group border',
              isCollapsed ? 'justify-center' : 'gap-2.5',
              location.pathname === '/settings'
                ? 'bg-[#35415A] text-white border-[#B6D894]/45'
                : 'text-[#C6CEDB] hover:text-white hover:bg-[#35415A]/55 border-transparent',
            )}
          >
            <Settings
              className={cn(
                'w-4 h-4 shrink-0',
                location.pathname === '/settings' ? 'text-[#B6D894]' : 'text-[#9BA6B8] group-hover:text-[#E0F8C7]',
              )}
            />
            {!isCollapsed && <span>Settings</span>}
          </NavLink>
        </nav>

        {/* User profile at bottom */}
        <div className="p-2.5 border-t border-[#35415A] bg-[#1B212E]">
          <div
            className={cn(
              'flex items-center p-2 rounded-lg bg-[#2A3346] border border-[#35415A]',
              isCollapsed ? 'justify-center' : 'justify-between gap-2',
            )}
            title={currentUser ? `${currentUser.displayName || 'User'} (${currentUser.email || ''})` : 'Researcher Profile'}
          >
            <div className="flex items-center gap-2.5 min-w-0">
              {currentUser?.photoURL ? (
                <img
                  src={currentUser.photoURL}
                  alt={currentUser.displayName || 'Profile'}
                  className="w-7 h-7 rounded-full object-cover border border-[#B6D894]/50 shrink-0"
                  referrerPolicy="no-referrer"
                />
              ) : (
                <div className="w-7 h-7 rounded-full bg-[#B6D894] text-[#202735] flex items-center justify-center text-xs font-semibold shrink-0">
                  {userInitials}
                </div>
              )}
              {!isCollapsed && (
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-white truncate">
                    {currentUser?.displayName || 'Researcher'}
                  </div>
                  <div className="text-[10px] text-[#B8C2D1] truncate flex items-center gap-1.5">
                    <span className="w-1.5 h-1.5 rounded-full bg-[#B6D894] inline-block shrink-0" />
                    <span className="truncate">{currentUser?.email || 'Workspace active'}</span>
                  </div>
                </div>
              )}
            </div>
            {!isCollapsed && (
              <button
                type="button"
                onClick={async () => {
                  try {
                    await signOut();
                  } catch (e) {
                    console.error('Logout error:', e);
                  }
                }}
                className="p-1.5 rounded-md text-[#A9B4C6] hover:text-white hover:bg-[#35415A] transition-colors shrink-0"
                title="Sign out"
                aria-label="Sign out"
              >
                <LogOut className="w-3.5 h-3.5" />
              </button>
            )}
          </div>
        </div>
      </aside>
    </>
  );
};
