'use client';

import React, { useEffect, useState } from 'react';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { EmptyState } from '@/components/ui/EmptyState';
import { facilitiesApi } from '@/lib/api';
import { Facility } from '@/types';
import { Building2, Search, MapPin, HardDrive, CheckCircle2, Plus, Pencil, AlertTriangle } from 'lucide-react';

export default function FacilitiesDirectoryPage() {
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedRegion, setSelectedRegion] = useState('All');
  const [isLoading, setIsLoading] = useState(true);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingFacility, setEditingFacility] = useState<Facility | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [formState, setFormState] = useState({
    code: '',
    name: '',
    facility_type: 'Specialized Referral Hospital',
    region: 'Addis Ababa',
    zone: '',
    woreda: '',
    latitude: 9.0142,
    longitude: 38.7525,
    storage_capacity_m3: 800,
    is_active: true,
  });

  const openCreateModal = () => {
    setEditingFacility(null);
    setFormState({
      code: '',
      name: '',
      facility_type: 'Specialized Referral Hospital',
      region: 'Addis Ababa',
      zone: '',
      woreda: '',
      latitude: 9.0142,
      longitude: 38.7525,
      storage_capacity_m3: 800,
      is_active: true,
    });
    setIsModalOpen(true);
  };

  const openEditModal = (facility: Facility) => {
    setEditingFacility(facility);
    setFormState({
      code: facility.code,
      name: facility.name,
      facility_type: facility.facility_type,
      region: facility.region,
      zone: facility.zone || '',
      woreda: facility.woreda || '',
      latitude: facility.latitude ?? 9.0142,
      longitude: facility.longitude ?? 38.7525,
      storage_capacity_m3: facility.storage_capacity_m3 ?? 800,
      is_active: facility.is_active,
    });
    setIsModalOpen(true);
  };

  const handleSaveFacility = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);
    setFeedback(null);
    try {
      if (editingFacility) {
        const updated = await facilitiesApi.update(editingFacility.id, {
          name: formState.name,
          facility_type: formState.facility_type,
          region: formState.region,
          zone: formState.zone || undefined,
          woreda: formState.woreda || undefined,
          latitude: Number(formState.latitude),
          longitude: Number(formState.longitude),
          storage_capacity_m3: Number(formState.storage_capacity_m3),
          is_active: formState.is_active,
        });
        setFacilities((prev) => prev.map((f) => (f.id === editingFacility.id ? updated : f)));
        setFeedback({ type: 'success', text: `Updated ${updated.name} configuration.` });
      } else {
        const created = await facilitiesApi.create({
          ...formState,
          latitude: Number(formState.latitude),
          longitude: Number(formState.longitude),
          storage_capacity_m3: Number(formState.storage_capacity_m3),
        });
        setFacilities((prev) => [created, ...prev]);
        setFeedback({ type: 'success', text: `Registered ${created.name} (${created.code}) in network directory.` });
      }
      setIsModalOpen(false);
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Failed to save facility record.' });
    } finally {
      setIsSaving(false);
    }
  };

  useEffect(() => {
    async function loadFacilities() {
      try {
        const data = await facilitiesApi.list();
        setFacilities(data);
      } catch (err: any) {
        setFeedback({ type: 'error', text: err?.message || 'Failed to load facilities directory.' });
      } finally {
        setIsLoading(false);
      }
    }
    loadFacilities();
  }, []);

  const regions = Array.from(new Set(facilities.map((f) => f.region))).filter(Boolean);

  const filteredFacilities = facilities.filter((f) => {
    const q = searchQuery.toLowerCase();
    const matchQuery =
      f.name.toLowerCase().includes(q) ||
      f.code.toLowerCase().includes(q) ||
      f.region.toLowerCase().includes(q);
    const matchRegion = selectedRegion === 'All' || f.region === selectedRegion;
    return matchQuery && matchRegion;
  });

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Ethiopian Healthcare Facilities Directory
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Geographic coordination, warehousing capacity, and cold-chain infrastructure across regional health networks.
          </p>
        </div>
        <Button variant="primary" size="sm" onClick={openCreateModal}>
          <Plus className="w-3.5 h-3.5 mr-1.5" />
          Register Facility
        </Button>
      </div>

      {feedback && (
        <div
          className={`p-3 rounded-xl border text-xs flex items-center gap-2 ${
            feedback.type === 'success'
              ? 'bg-emerald-50 border-emerald-200 text-emerald-800'
              : 'bg-rose-50 border-rose-200 text-rose-800'
          }`}
        >
          {feedback.type === 'success' ? (
            <CheckCircle2 className="w-4 h-4 text-emerald-600 shrink-0" />
          ) : (
            <AlertTriangle className="w-4 h-4 text-rose-600 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Filter and Search */}
      <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 bg-white p-4 rounded-xl border border-slate-200/80 shadow-xs">
        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            placeholder="Search facility name, code, or city..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        <div>
          <select
            value={selectedRegion}
            onChange={(e) => setSelectedRegion(e.target.value)}
            className="w-full px-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 text-slate-800"
          >
            <option value="All">All Regions</option>
            {regions.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </select>
        </div>
      </div>

      {/* Facilities Cards Grid */}
      <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
        {filteredFacilities.map((f) => (
          <div
            key={f.id}
            className="p-5 bg-white rounded-xl border border-slate-200/80 shadow-xs hover:border-blue-300 transition-colors space-y-3"
          >
            <div className="flex items-start justify-between gap-3">
              <div className="space-y-1">
                <span className="font-mono text-[10px] text-blue-600 bg-blue-50 px-2 py-0.5 rounded font-semibold border border-blue-200">
                  {f.code}
                </span>
                <h3 className="font-bold text-slate-900 text-sm">{f.name}</h3>
                <div className="text-xs text-slate-500 font-medium">{f.facility_type}</div>
              </div>
              <Badge variant={f.is_active ? 'success' : 'default'}>
                {f.is_active ? 'Online' : 'Inactive'}
              </Badge>
            </div>

            <div className="grid grid-cols-2 gap-2 pt-2 border-t border-slate-100 text-xs text-slate-600">
              <div className="flex items-center gap-1.5">
                <MapPin className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                <span className="truncate">
                  {f.zone ? `${f.zone}, ` : ''}{f.region}
                </span>
              </div>
              <div className="flex items-center gap-1.5">
                <HardDrive className="w-3.5 h-3.5 text-slate-400 shrink-0" />
                <span>{(f.storage_capacity_m3 ?? 0).toLocaleString()} m³ capacity</span>
              </div>
            </div>

            <div className="flex items-center justify-between pt-1">
              <div className="text-[11px] text-slate-400 font-mono">
                GPS: {(f.latitude ?? 0).toFixed(4)}°N, {(f.longitude ?? 0).toFixed(4)}°E
              </div>
              <Button variant="outline" size="sm" onClick={() => openEditModal(f)}>
                <Pencil className="w-3 h-3 mr-1" />
                Edit
              </Button>
            </div>
          </div>
        ))}
      </div>

      {!isLoading && filteredFacilities.length === 0 && (
        <EmptyState
          title="No Facilities Match Filter"
          description="Try clearing the region or search filter, or register a new network facility."
        />
      )}

      <Modal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title={editingFacility ? `Edit ${editingFacility.code}` : 'Register Healthcare Facility'}
        subtitle="Coordinates and storage capacity directly feed the Haversine distance & SCIP MILP optimization solver."
      >
        <form onSubmit={handleSaveFacility} className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Facility Code</label>
              <input
                type="text"
                required
                disabled={Boolean(editingFacility)}
                value={formState.code}
                onChange={(e) => setFormState({ ...formState, code: e.target.value })}
                placeholder="ETH-ADD-ALERT"
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg disabled:bg-slate-100"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Region</label>
              <input
                type="text"
                required
                value={formState.region}
                onChange={(e) => setFormState({ ...formState, region: e.target.value })}
                placeholder="Addis Ababa"
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Facility Name</label>
            <input
              type="text"
              required
              value={formState.name}
              onChange={(e) => setFormState({ ...formState, name: e.target.value })}
              placeholder="ALERT Comprehensive Specialized Hospital"
              className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
            />
          </div>
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Facility Type</label>
              <select
                value={formState.facility_type}
                onChange={(e) => setFormState({ ...formState, facility_type: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              >
                <option value="Specialized Referral Hospital">Specialized Referral Hospital</option>
                <option value="Teaching & Referral Hospital">Teaching &amp; Referral Hospital</option>
                <option value="Comprehensive Specialized Hospital">Comprehensive Specialized Hospital</option>
                <option value="General Hospital">General Hospital</option>
                <option value="Primary Health Center">Primary Health Center</option>
              </select>
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Storage Capacity (m³)</label>
              <input
                type="number"
                min={0}
                value={formState.storage_capacity_m3}
                onChange={(e) => setFormState({ ...formState, storage_capacity_m3: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3 items-end">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Latitude (°N)</label>
              <input
                type="number"
                step="0.0001"
                value={formState.latitude}
                onChange={(e) => setFormState({ ...formState, latitude: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Longitude (°E)</label>
              <input
                type="number"
                step="0.0001"
                value={formState.longitude}
                onChange={(e) => setFormState({ ...formState, longitude: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
            <label className="flex items-center gap-2 py-1.5 cursor-pointer">
              <input
                type="checkbox"
                checked={formState.is_active}
                onChange={(e) => setFormState({ ...formState, is_active: e.target.checked })}
                className="rounded border-slate-300 text-blue-600"
              />
              <span className="font-semibold text-slate-700">Active Online</span>
            </label>
          </div>
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
            <Button type="button" variant="outline" size="sm" onClick={() => setIsModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" isLoading={isSaving}>
              {editingFacility ? 'Save Changes' : 'Register Facility'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
