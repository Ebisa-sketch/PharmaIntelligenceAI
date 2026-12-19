'use client';

import React, { useState, useRef, useEffect } from 'react';
import Link from 'next/link';
import { usePathname, useRouter } from 'next/navigation';
import { useAuth } from '@/context/AuthContext';
import {
  LayoutDashboard,
  Package,
  Layers,
  CalendarClock,
  History,
  TrendingUp,
  AlertTriangle,
  Clock,
  RefreshCw,
  CheckCircle2,
  Building2,
  FileBarChart2,
  LogOut,
  ChevronRight,
  ChevronLeft,
  ChevronDown,
  Activity,
  Menu,
  X,
  Cpu,
  Users,
  ShieldCheck,
  Settings as SettingsIcon,
  Bell,
  UploadCloud,
  Mail,
} from 'lucide-react';
import { notificationsApi } from '@/lib/api';
import { NotificationItem } from '@/types';

interface NavItem {
  name: string;
  href: string;
  icon: React.ElementType;
  roles?: string[];
}

const ROLE_NORMALIZATION_MAP: Record<string, string> = {
  system_admin: 'admin',
  facility_pharmacy_manager: 'pharmacy_manager',
  pharmacist: 'pharmacy_manager',
  inventory_manager: 'pharmacy_manager',
  regional_supply_chain_manager: 'regional_manager',
  clinical_director: 'regional_manager',
  data_officer: 'data_analyst',
  researcher: 'data_analyst',
};

function normalizeRoleName(rawRole?: string | null): string {
  const cleaned = (rawRole || '').trim().toLowerCase();
  return ROLE_NORMALIZATION_MAP[cleaned] || cleaned;
}

const ALL_AUTHENTICATED_ROLES = [
  'admin',
  'pharmacy_manager',
  'regional_manager',
  'data_analyst',
  'auditor',
];

const navSections: { title: string; items: NavItem[] }[] = [
  {
    title: 'Operations & Stock',
    items: [
      {
        name: 'Executive Overview',
        href: '/dashboard',
        icon: LayoutDashboard,
        roles: ALL_AUTHENTICATED_ROLES,
      },
      {
        name: 'Medicine Inventory',
        href: '/inventory',
        icon: Package,
        roles: ALL_AUTHENTICATED_ROLES,
      },
      {
        name: 'NEML Medicines',
        href: '/inventory/medicines',
        icon: Layers,
        roles: ['admin', 'pharmacy_manager', 'regional_manager', 'data_analyst'],
      },
      {
        name: 'Batch Lot Tracking',
        href: '/inventory/batches',
        icon: CalendarClock,
        roles: ALL_AUTHENTICATED_ROLES,
      },
      {
        name: 'Bin-Card Transactions',
        href: '/inventory/transactions',
        icon: History,
        roles: ['admin', 'pharmacy_manager', 'regional_manager', 'auditor'],
      },
      {
        name: 'Data & Ledger Import',
        href: '/inventory/import',
        icon: UploadCloud,
        roles: ['admin', 'pharmacy_manager', 'data_analyst'],
      },
    ],
  },
  {
    title: 'AI Decision Engines',
    items: [
      {
        name: 'Demand Forecasting',
        href: '/forecasting',
        icon: TrendingUp,
        roles: ['admin', 'pharmacy_manager', 'regional_manager', 'data_analyst'],
      },
      {
        name: 'Stockout Intelligence',
        href: '/stockout-intelligence',
        icon: AlertTriangle,
        roles: ALL_AUTHENTICATED_ROLES,
      },
      {
        name: 'Expiry Prevention',
        href: '/expiry-prevention',
        icon: Clock,
        roles: ALL_AUTHENTICATED_ROLES,
      },
      {
        name: 'Redistribution Optimizer',
        href: '/redistribution',
        icon: RefreshCw,
        roles: ['admin', 'pharmacy_manager', 'regional_manager'],
      },
      {
        name: 'AI Model Laboratory',
        href: '/ai-laboratory',
        icon: Cpu,
        roles: ['admin', 'regional_manager', 'data_analyst'],
      },
    ],
  },
  {
    title: 'Governance & Analytics',
    items: [
      {
        name: 'Data Quality (DQI)',
        href: '/data-quality',
        icon: CheckCircle2,
        roles: ['admin', 'pharmacy_manager', 'regional_manager', 'data_analyst', 'auditor'],
      },
      {
        name: 'Reports & Analytics',
        href: '/reports',
        icon: FileBarChart2,
        roles: ALL_AUTHENTICATED_ROLES,
      },
      {
        name: 'Audit & Compliance',
        href: '/audit-logs',
        icon: ShieldCheck,
        roles: ['admin', 'auditor'],
      },
    ],
  },
  {
    title: 'Administration',
    items: [
      {
        name: 'Facilities Directory',
        href: '/facilities',
        icon: Building2,
        roles: ALL_AUTHENTICATED_ROLES,
      },
      { name: 'User Management', href: '/users', icon: Users, roles: ['admin'] },
      { name: 'System Settings', href: '/settings', icon: SettingsIcon, roles: ['admin'] },
    ],
  },
];

const ALLOW_MOCK_FALLBACK = process.env.NEXT_PUBLIC_APP_ENV !== 'production';

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const pathname = usePathname();
  const router = useRouter();
  const { user, isAuthenticated, isLoading: authLoading, logout } = useAuth();
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
  const [desktopCollapsed, setDesktopCollapsed] = useState(false);
  const [notificationsOpen, setNotificationsOpen] = useState(false);
  const [topProfileOpen, setTopProfileOpen] = useState(false);
  const [sidebarProfileOpen, setSidebarProfileOpen] = useState(false);
  const [liveAlerts, setLiveAlerts] = useState<NotificationItem[]>([]);
  const [notificationsLoaded, setNotificationsLoaded] = useState(false);
  const notifRef = useRef<HTMLDivElement>(null);
  const topProfileRef = useRef<HTMLDivElement>(null);
  const sidebarProfileRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!authLoading && !isAuthenticated) {
      router.replace('/login');
    }
  }, [authLoading, isAuthenticated, router]);

  useEffect(() => {
    if (authLoading || !isAuthenticated) return;
    async function loadAlerts() {
      try {
        const notifs = await notificationsApi.list(undefined, 8);
        setLiveAlerts(notifs || []);
        setNotificationsLoaded(true);
      } catch (err) {
        console.error('Failed to load notifications in layout:', err);
      }
    }
    loadAlerts();
  }, [authLoading, isAuthenticated]);

  const handleAlertClick = async (alert: any) => {
    setNotificationsOpen(false);
    if (alert?.id && !alert.isRead && notificationsLoaded) {
      setLiveAlerts((prev) =>
        prev.map((item) => (item.id === alert.id ? { ...item, isRead: true } : item))
      );
      await notificationsApi.markRead(alert.id);
    }
  };

  const handleMarkAllHeaderRead = async () => {
    setLiveAlerts((prev) => prev.map((item) => ({ ...item, isRead: true })));
    await notificationsApi.markAllRead();
  };

  useEffect(() => {
    function handleClickOutside(event: MouseEvent) {
      const target = event.target as Node;
      if (notifRef.current && !notifRef.current.contains(target)) {
        setNotificationsOpen(false);
      }
      if (topProfileRef.current && !topProfileRef.current.contains(target)) {
        setTopProfileOpen(false);
      }
      if (sidebarProfileRef.current && !sidebarProfileRef.current.contains(target)) {
        setSidebarProfileOpen(false);
      }
    }
    function handleEscape(event: KeyboardEvent) {
      if (event.key === 'Escape') {
        setNotificationsOpen(false);
        setTopProfileOpen(false);
        setSidebarProfileOpen(false);
      }
    }
    document.addEventListener('mousedown', handleClickOutside);
    document.addEventListener('keydown', handleEscape);
    return () => {
      document.removeEventListener('mousedown', handleClickOutside);
      document.removeEventListener('keydown', handleEscape);
    };
  }, []);

  const isActive = (href: string) => {
    if (href === '/dashboard' || href === '/inventory') return pathname === href;
    return pathname === href || pathname.startsWith(`${href}/`);
  };

  const canViewItem = (item: NavItem) => {
    if (!item.roles || item.roles.length === 0) return true;
    const canonicalRole = normalizeRoleName(user?.role);
    if (!canonicalRole) return false;
    return item.roles.includes(canonicalRole);
  };

  const isRoutePermitted = () => {
    if (!pathname || pathname === '/notifications') return true;
    const allItems = navSections.flatMap((section) => section.items);
    const matching = allItems
      .filter((item) => pathname === item.href || pathname.startsWith(`${item.href}/`))
      .sort((a, b) => b.href.length - a.href.length);
    if (matching.length === 0) return true;
    return canViewItem(matching[0]);
  };

  const unreadCount = liveAlerts.filter((a) => !a.isRead).length;
  const currentSectionTitle =
    pathname.split('/')[1]?.replace(/-/g, ' ') || 'Executive Overview';
  const normalizedRole = normalizeRoleName(user?.role);
  const hasGlobalScope = ['admin', 'data_analyst', 'auditor'].includes(normalizedRole);
  const hasRegionalScope = normalizedRole === 'regional_manager';
  const displayRole = normalizedRole.replace(/_/g, ' ') || 'Healthcare Staff';
  const displayFacility =
    user?.facility_name ||
    (hasGlobalScope
      ? 'National Network'
      : hasRegionalScope
      ? 'Regional Network'
      : 'Unassigned Facility');
  const displayFacilityCode = user?.facility_id
    ? `ETH-FAC-${user.facility_id}`
    : hasGlobalScope
    ? 'ETH-NAT'
    : hasRegionalScope
    ? 'ETH-REG'
    : 'ETH-UNASSIGNED';
  const accessScopeLabel = hasGlobalScope
    ? 'National Network'
    : hasRegionalScope
    ? 'Regional Network'
    : 'Facility-Scoped';

  const renderProfileDropdown = (onClose: () => void, positionClass: string) => (
    <div
      role="dialog"
      aria-label="User Profile Summary"
      className={`absolute ${positionClass} w-72 bg-white rounded-2xl shadow-xl border border-slate-200 p-3.5 z-50 text-xs text-slate-800`}
    >
      <div className="flex items-start gap-3 pb-3 border-b border-slate-100">
        <div className="w-10 h-10 rounded-xl bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center font-bold text-sm shrink-0">
          {user?.full_name?.charAt(0) || 'U'}
        </div>
        <div className="min-w-0 flex-1">
          <div className="flex items-center justify-between gap-2">
            <span className="font-bold text-slate-900 truncate">
              {user?.full_name || 'System User'}
            </span>
            <span
              className={`shrink-0 px-1.5 py-0.5 rounded-full text-[10px] font-semibold ${
                user?.is_active !== false
                  ? 'bg-emerald-50 text-emerald-700 border border-emerald-200'
                  : 'bg-rose-50 text-rose-700 border border-rose-200'
              }`}
            >
              {user?.is_active !== false ? 'Active' : 'Inactive'}
            </span>
          </div>
          <div className="flex items-center gap-1 text-[11px] text-slate-500 mt-0.5 truncate">
            <Mail className="w-3 h-3 shrink-0" />
            <span className="truncate">{user?.email || 'user@pharmaintelligence.et'}</span>
          </div>
          <span className="inline-block mt-1.5 px-2 py-0.5 rounded-md bg-blue-50 text-blue-700 border border-blue-200 text-[10px] font-semibold capitalize">
            {displayRole}
          </span>
        </div>
      </div>

      <div className="py-2.5 space-y-2 border-b border-slate-100 text-[11px]">
        <div className="flex items-start gap-2">
          <Building2 className="w-3.5 h-3.5 text-slate-400 shrink-0 mt-0.5" />
          <div className="min-w-0">
            <div className="text-slate-400 uppercase tracking-wider text-[10px] font-semibold">
              Assigned Facility
            </div>
            <div className="font-semibold text-slate-800 truncate">{displayFacility}</div>
            <div className="font-mono text-[10px] text-slate-500">{displayFacilityCode}</div>
          </div>
        </div>
        <div className="flex items-center justify-between">
          <span className="flex items-center gap-1.5 text-slate-500">
            <ShieldCheck className="w-3.5 h-3.5 text-slate-400" />
            Access Scope
          </span>
          <span className="font-semibold text-slate-800">{accessScopeLabel}</span>
        </div>
      </div>

      <div className="pt-2 flex items-center justify-between gap-2">
        <Link
          href="/settings"
          onClick={onClose}
          className="flex-1 text-center py-1.5 px-2.5 rounded-lg bg-slate-50 hover:bg-slate-100 text-slate-700 font-semibold transition-colors"
        >
          Preferences
        </Link>
        <button
          type="button"
          onClick={() => {
            onClose();
            logout();
          }}
          className="flex items-center justify-center gap-1.5 py-1.5 px-3 rounded-lg bg-rose-50 hover:bg-rose-100 text-rose-700 font-semibold transition-colors"
        >
          <LogOut className="w-3.5 h-3.5" />
          Sign Out
        </button>
      </div>
    </div>
  );

  if (authLoading || !isAuthenticated) {
    return (
      <div className="h-screen w-screen flex items-center justify-center bg-slate-100 text-slate-600 text-xs font-medium">
        Verifying clinical session...
      </div>
    );
  }

  return (
    <div className="h-screen w-screen overflow-hidden flex bg-slate-100/70 text-slate-900 font-sans">
      {/* Mobile Backdrop */}
      {mobileMenuOpen && (
        <div
          className="fixed inset-0 z-40 bg-slate-950/60 backdrop-blur-xs lg:hidden"
          onClick={() => setMobileMenuOpen(false)}
        />
      )}

      {/* Executive Clinical Sidebar */}
      <aside
        className={`fixed inset-y-0 left-0 z-50 h-screen bg-[#091224] text-slate-100 flex flex-col border-r border-slate-800/90 shadow-xl transition-all duration-200 lg:translate-x-0 ${
          mobileMenuOpen ? 'translate-x-0' : '-translate-x-full'
        } lg:static lg:h-screen lg:shrink-0 ${
          desktopCollapsed ? 'lg:w-[78px]' : 'lg:w-[272px]'
        } w-[272px]`}
      >
        {/* Brand Header */}
        <div className="h-16 shrink-0 flex items-center justify-between px-4 border-b border-slate-800/90 bg-[#050b16]">
          <Link
            href="/dashboard"
            className={`flex items-center gap-3 overflow-hidden ${
              desktopCollapsed ? 'mx-auto' : ''
            }`}
          >
            <div className="w-9 h-9 rounded-xl bg-gradient-to-br from-blue-500 via-sky-500 to-emerald-500 flex items-center justify-center text-white shadow-md shadow-blue-950/50 shrink-0 ring-1 ring-white/20">
              <Activity className="w-4 h-4" strokeWidth={2.4} />
            </div>
            {!desktopCollapsed && (
              <div className="min-w-0">
                <span className="font-bold text-[15px] tracking-tight text-white block truncate leading-tight">
                  PharmaIntelligence
                </span>
                <span className="text-[10px] block text-sky-300/90 font-semibold tracking-[0.09em] uppercase truncate mt-0.5">
                  Ethiopian Health DSS
                </span>
              </div>
            )}
          </Link>
          <button
            onClick={() => setMobileMenuOpen(false)}
            className="text-slate-300 hover:text-white lg:hidden p-1.5 rounded-lg hover:bg-slate-800 transition-colors"
            aria-label="Close Sidebar"
          >
            <X className="w-5 h-5" />
          </button>
        </div>

        {/* Navigation Sections */}
        <nav className="sidebar-scroll flex-1 px-3 py-5 space-y-6 overflow-y-auto">
          {navSections.map((section) => {
            const visibleItems = section.items.filter(canViewItem);
            if (visibleItems.length === 0) return null;
            return (
              <div key={section.title} className="space-y-1.5">
                {!desktopCollapsed && (
                  <div className="px-3 text-[11px] font-bold text-slate-400 uppercase tracking-[0.08em] mb-2 truncate">
                    {section.title}
                  </div>
                )}
                {visibleItems.map((item) => {
                  const active = isActive(item.href);
                  const Icon = item.icon;
                  return (
                    <Link
                      key={item.href}
                      href={item.href as any}
                      onClick={() => setMobileMenuOpen(false)}
                      title={desktopCollapsed ? item.name : undefined}
                      className={`group relative flex items-center ${
                        desktopCollapsed ? 'justify-center px-2 py-2.5' : 'px-3 py-2.5'
                      } text-[13px] font-medium rounded-xl border transition-all duration-150 focus:outline-none focus:ring-2 focus:ring-sky-400/60 ${
                        active
                          ? 'bg-gradient-to-r from-blue-600 to-indigo-600 text-white font-semibold border-blue-400/50 shadow-md shadow-blue-950/60'
                          : 'text-slate-200 border-transparent hover:bg-slate-800/95 hover:text-white hover:border-slate-600/80 hover:shadow-sm'
                      }`}
                    >
                      {/* Distinct left rail indicator (bright on active, sky accent on hover) */}
                      {!desktopCollapsed && (
                        <span
                          aria-hidden="true"
                          className={`absolute left-0 top-2 bottom-2 w-1 rounded-r-full transition-opacity duration-150 ${
                            active
                              ? 'bg-white opacity-100'
                              : 'bg-sky-400 opacity-0 group-hover:opacity-100'
                          }`}
                        />
                      )}
                      <div
                        className={`flex items-center gap-3 min-w-0 transition-transform duration-150 ${
                          !desktopCollapsed && !active ? 'group-hover:translate-x-0.5' : ''
                        }`}
                      >
                        <Icon
                          className={`w-[17px] h-[17px] shrink-0 transition-colors duration-150 ${
                            active
                              ? 'text-white'
                              : 'text-slate-400 group-hover:text-sky-300'
                          }`}
                        />
                        {!desktopCollapsed && (
                          <span className="truncate tracking-[-0.01em]">{item.name}</span>
                        )}
                      </div>
                    </Link>
                  );
                })}
              </div>
            );
          })}
        </nav>

        {/* Desktop Collapse Toggle */}
        <div className="hidden lg:flex items-center justify-between px-3 py-2.5 border-t border-slate-800/90 bg-[#060d1b]">
          {!desktopCollapsed && (
            <span className="text-[11px] font-mono text-slate-400 px-1.5">ET-DSS v1.0</span>
          )}
          <button
            onClick={() => setDesktopCollapsed(!desktopCollapsed)}
            className={`px-2.5 py-1.5 rounded-lg border border-transparent text-slate-300 hover:text-white hover:bg-slate-800 hover:border-slate-700 transition-all ${
              desktopCollapsed ? 'mx-auto' : ''
            }`}
            title={desktopCollapsed ? 'Expand Sidebar' : 'Collapse Sidebar'}
          >
            {desktopCollapsed ? (
              <ChevronRight className="w-4 h-4" />
            ) : (
              <div className="flex items-center gap-1.5 text-xs font-medium">
                <ChevronLeft className="w-3.5 h-3.5" />
                <span>Collapse</span>
              </div>
            )}
          </button>
        </div>

        {/* User Footer Card */}
        <div className="relative p-3 border-t border-slate-800/90 bg-[#050b16]" ref={sidebarProfileRef}>
          {sidebarProfileOpen &&
            renderProfileDropdown(
              () => setSidebarProfileOpen(false),
              desktopCollapsed ? 'left-full bottom-3 ml-2' : 'left-3 bottom-full mb-2'
            )}
          <div
            className={`flex ${
              desktopCollapsed
                ? 'flex-col gap-2 items-center py-2.5 px-1'
                : 'items-center justify-between p-2'
            } rounded-xl bg-slate-900 border border-slate-700/70`}
          >
            <button
              type="button"
              onClick={() => setSidebarProfileOpen((prev) => !prev)}
              aria-expanded={sidebarProfileOpen}
              aria-label="Toggle sidebar profile summary"
              className="flex items-center gap-2.5 min-w-0 flex-1 text-left rounded-lg p-1 hover:bg-slate-800/80 transition-colors focus:outline-none focus:ring-2 focus:ring-sky-400/60"
            >
              <div className="w-9 h-9 rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center font-bold text-xs shrink-0 ring-1 ring-white/15">
                {user?.full_name?.charAt(0) || 'U'}
              </div>
              {!desktopCollapsed && (
                <div className="min-w-0 flex-1">
                  <div className="text-xs font-semibold text-white truncate">
                    {user?.full_name || 'System User'}
                  </div>
                  <div className="text-[11px] text-sky-300/90 font-medium capitalize truncate">
                    {displayRole}
                  </div>
                </div>
              )}
            </button>
            <button
              onClick={() => logout()}
              title="Logout"
              aria-label="Logout"
              className="p-2 text-slate-300 hover:text-rose-300 hover:bg-rose-500/20 border border-transparent hover:border-rose-500/40 rounded-lg transition-all shrink-0"
            >
              <LogOut className="w-4 h-4" />
            </button>
          </div>
        </div>
      </aside>

      {/* Main Content Area */}
      <div className="flex-1 flex flex-col h-screen min-w-0 overflow-hidden">
        {/* Top Executive Bar */}
        <header className="h-16 shrink-0 bg-white border-b border-slate-200 px-4 sm:px-6 flex items-center justify-between z-30 shadow-2xs">
          <div className="flex items-center gap-3 min-w-0">
            <button
              onClick={() => setMobileMenuOpen(true)}
              className="p-2 -ml-2 text-slate-700 hover:text-slate-950 lg:hidden rounded-lg hover:bg-slate-100 transition-colors"
              aria-label="Open Sidebar"
            >
              <Menu className="w-5 h-5" />
            </button>
            <div className="flex items-center gap-2 text-xs text-slate-500 min-w-0">
              <span className="font-semibold text-slate-800 hidden sm:inline">
                Operational Console
              </span>
              <ChevronRight className="w-3.5 h-3.5 text-slate-400 hidden sm:inline" />
              <span className="text-slate-900 capitalize font-semibold truncate text-sm sm:text-xs">
                {currentSectionTitle}
              </span>
            </div>
          </div>

          <div className="flex items-center gap-3">
            <div className="hidden md:flex items-center gap-2 px-3 py-1.5 rounded-full bg-emerald-50/70 border border-emerald-200 text-xs font-semibold text-emerald-800">
              <span className="w-2 h-2 rounded-full bg-emerald-500" />
              <span>Decision Support Ready</span>
            </div>

            {/* Notifications Dropdown */}
            <div className="relative" ref={notifRef}>
              <button
                onClick={() => setNotificationsOpen(!notificationsOpen)}
                className={`p-2 rounded-lg border transition-all relative ${
                  notificationsOpen
                    ? 'bg-slate-100 border-slate-300 text-slate-900'
                    : 'bg-white border-slate-200 text-slate-700 hover:text-slate-950 hover:bg-slate-50 hover:border-slate-300'
                }`}
                title="Notifications"
                aria-expanded={notificationsOpen}
              >
                <Bell className="w-4 h-4" />
                {unreadCount > 0 && (
                  <span className="absolute -top-1 -right-1 min-w-[16px] h-4 px-1 rounded-full bg-rose-600 text-white text-[10px] font-bold flex items-center justify-center">
                    {unreadCount}
                  </span>
                )}
              </button>

              {notificationsOpen && (
                <div className="absolute right-0 mt-2 w-80 sm:w-96 bg-white rounded-2xl shadow-xl border border-slate-200 py-3 z-50 text-xs">
                  <div className="flex items-center justify-between px-4 pb-2.5 border-b border-slate-100">
                    <span className="font-semibold text-slate-900">Priority Alerts</span>
                    <div className="flex items-center gap-2">
                      {unreadCount > 0 && (
                        <button
                          type="button"
                          onClick={handleMarkAllHeaderRead}
                          className="text-[11px] text-blue-600 hover:text-blue-700 font-semibold"
                        >
                          Mark all read
                        </button>
                      )}
                      <span className="text-[11px] bg-slate-100 text-slate-700 font-bold px-2 py-0.5 rounded-full">
                        {unreadCount} Unread
                      </span>
                    </div>
                  </div>

                  <div className="divide-y divide-slate-100 max-h-72 overflow-y-auto">
                    {!notificationsLoaded ? (
                      <div className="px-4 py-6 text-center text-slate-500">
                        {ALLOW_MOCK_FALLBACK ? 'Loading clinical alerts...' : 'Synchronizing live alerts...'}
                      </div>
                    ) : liveAlerts.length === 0 ? (
                      <div className="px-4 py-6 text-center text-slate-500">
                        All alerts reviewed. Zero active anomalies.
                      </div>
                    ) : (
                      liveAlerts.map((alert: any) => (
                        <Link
                          key={alert.id}
                          href={(alert.actionUrl || alert.href || '/notifications') as any}
                          onClick={() => handleAlertClick(alert)}
                          className={`block px-4 py-2.5 hover:bg-slate-50 transition ${
                            alert.isRead ? 'opacity-65' : ''
                          }`}
                        >
                          <div className="flex items-center justify-between">
                            <span
                              className={`px-2 py-0.5 rounded text-[10px] font-bold uppercase tracking-wider ${
                                alert.severity === 'critical'
                                  ? 'bg-rose-100 text-rose-800'
                                  : alert.severity === 'high'
                                  ? 'bg-amber-100 text-amber-800'
                                  : 'bg-blue-100 text-blue-800'
                              }`}
                            >
                              {alert.severity}
                            </span>
                            <span className="text-[11px] text-slate-500">
                              {alert.timestamp
                                ? new Date(alert.timestamp).toLocaleTimeString([], {
                                    hour: '2-digit',
                                    minute: '2-digit',
                                  })
                                : alert.time || 'Recent'}
                            </span>
                          </div>
                          <div className="font-semibold text-slate-900 mt-1 truncate">
                            {alert.title}
                          </div>
                          <div className="text-[11px] text-slate-600 mt-0.5 truncate">
                            {alert.facility}
                          </div>
                        </Link>
                      ))
                    )}
                  </div>

                  <div className="px-4 pt-2.5 border-t border-slate-100 flex items-center justify-between text-[11px]">
                    <span className="text-slate-500">Clinical Alert Stream</span>
                    <Link
                      href="/notifications"
                      onClick={() => setNotificationsOpen(false)}
                      className="text-blue-600 hover:text-blue-700 font-semibold flex items-center gap-1"
                    >
                      View all alerts <ChevronRight className="w-3 h-3" />
                    </Link>
                  </div>
                </div>
              )}
            </div>

            {/* User Profile Short-Info Dropdown */}
            <div className="relative border-l border-slate-200 pl-3" ref={topProfileRef}>
              <button
                type="button"
                onClick={() => {
                  setNotificationsOpen(false);
                  setTopProfileOpen((prev) => !prev);
                }}
                aria-expanded={topProfileOpen}
                aria-label="Open profile summary"
                className={`flex items-center gap-2.5 rounded-xl px-2 py-1.5 border transition-all ${
                  topProfileOpen
                    ? 'bg-slate-100 border-slate-300'
                    : 'bg-white border-transparent hover:bg-slate-50 hover:border-slate-200'
                }`}
              >
                <div className="w-8 h-8 rounded-lg bg-gradient-to-br from-blue-600 to-indigo-600 text-white flex items-center justify-center font-bold text-xs shrink-0">
                  {user?.full_name?.charAt(0) || 'U'}
                </div>
                <div className="text-left hidden xl:block min-w-0">
                  <div className="text-xs font-semibold text-slate-900 truncate max-w-[190px]">
                    {displayFacility}
                  </div>
                  <div className="text-[11px] font-mono text-slate-600 truncate">
                    {displayFacilityCode} · <span className="capitalize font-sans">{displayRole}</span>
                  </div>
                </div>
                <ChevronDown
                  className={`w-3.5 h-3.5 text-slate-500 transition-transform ${
                    topProfileOpen ? 'rotate-180' : ''
                  }`}
                />
              </button>

              {topProfileOpen && renderProfileDropdown(() => setTopProfileOpen(false), 'right-0 mt-2')}
            </div>
          </div>
        </header>

        {/* Main Scroll Container */}
        <main className="flex-1 p-4 sm:p-6 lg:p-8 overflow-y-auto">
          {isRoutePermitted() ? (
            children
          ) : (
            <div className="max-w-lg mx-auto mt-16 bg-white rounded-2xl border border-rose-200 shadow-sm p-6 text-center space-y-3">
              <div className="w-11 h-11 rounded-xl bg-rose-50 text-rose-600 flex items-center justify-center mx-auto">
                <ShieldCheck className="w-6 h-6" />
              </div>
              <h2 className="text-base font-bold text-slate-900">
                Role Access Restricted
              </h2>
              <p className="text-xs text-slate-600">
                Your current RBAC role (<span className="font-semibold capitalize">{displayRole}</span>) does not include access to <span className="font-mono">{pathname}</span>.
              </p>
              <div className="pt-2">
                <Link
                  href="/dashboard"
                  className="inline-flex items-center gap-1.5 px-4 py-2 rounded-lg bg-slate-900 text-white text-xs font-semibold hover:bg-slate-800 transition-colors"
                >
                  Return to Executive Overview
                </Link>
              </div>
            </div>
          )}
        </main>
      </div>
    </div>
  );
}
