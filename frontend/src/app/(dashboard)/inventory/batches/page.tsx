'use client';

import React, { useEffect, useState } from 'react';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { EmptyState } from '@/components/ui/EmptyState';
import { batchesApi, facilitiesApi, medicinesApi } from '@/lib/api';
import { useAuth } from '@/hooks/useAuth';
import { BatchItem, Facility, Medicine } from '@/types';
import { Search, Plus, Pencil, CheckCircle2, AlertTriangle } from 'lucide-react';

export default function BatchesPage() {
  const { user } = useAuth();
  const canMutateBatches = [
    'admin',
    'system_admin',
    'pharmacy_manager',
    'facility_pharmacy_manager',
    'pharmacist',
    'inventory_manager',
  ].includes((user?.role || '').toLowerCase());
  const [batches, setBatches] = useState<BatchItem[]>([]);
  const [facilities, setFacilities] = useState<Facility[]>([]);
  const [medicines, setMedicines] = useState<Medicine[]>([]);
  const [selectedFacility, setSelectedFacility] = useState<number | undefined>(undefined);
  const [selectedStatus, setSelectedStatus] = useState<string>('All');
  const [searchQuery, setSearchQuery] = useState('');
  const [isLoading, setIsLoading] = useState(true);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingBatch, setEditingBatch] = useState<BatchItem | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const [formState, setFormState] = useState({
    facility_id: 1,
    medicine_id: 1,
    batch_number: '',
    expiry_date: new Date(Date.now() + 180 * 86400000).toISOString().slice(0, 10),
    quantity_initial: 500,
    quantity_remaining: 500,
    unit_cost_etb: 25.0,
    status: 'Active',
  });

  useEffect(() => {
    async function loadData() {
      try {
        const [facs, meds, bList] = await Promise.all([
          facilitiesApi.list(),
          medicinesApi.list(),
          batchesApi.list(selectedFacility, undefined, selectedStatus === 'All' ? undefined : selectedStatus),
        ]);
        setFacilities(facs);
        setMedicines(meds);
        setBatches(bList);
      } catch (err: any) {
        setFeedback({ type: 'error', text: err?.message || 'Failed to load batch lots.' });
      } finally {
        setIsLoading(false);
      }
    }
    loadData();
  }, [selectedFacility, selectedStatus]);

  const openCreateModal = () => {
    setEditingBatch(null);
    setFormState({
      facility_id: facilities[0]?.id || 1,
      medicine_id: medicines[0]?.id || 1,
      batch_number: '',
      expiry_date: new Date(Date.now() + 180 * 86400000).toISOString().slice(0, 10),
      quantity_initial: 500,
      quantity_remaining: 500,
      unit_cost_etb: 25.0,
      status: 'Active',
    });
    setIsModalOpen(true);
  };

  const openEditModal = (batch: BatchItem) => {
    setEditingBatch(batch);
    setFormState({
      facility_id: batch.facility_id,
      medicine_id: batch.medicine_id,
      batch_number: batch.batch_number,
      expiry_date: batch.expiry_date,
      quantity_initial: batch.initial_quantity ?? 500,
      quantity_remaining: batch.current_quantity ?? 0,
      unit_cost_etb: batch.unit_cost ?? 25.0,
      status: batch.status,
    });
    setIsModalOpen(true);
  };

  const handleSaveBatch = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);
    setFeedback(null);
    try {
      if (editingBatch) {
        await batchesApi.update(editingBatch.id, {
          quantity_remaining: Number(formState.quantity_remaining),
          unit_cost_etb: Number(formState.unit_cost_etb),
          status: formState.status,
        });
        setBatches((prev) =>
          prev.map((b) =>
            b.id === editingBatch.id
              ? {
                  ...b,
                  current_quantity: Number(formState.quantity_remaining),
                  unit_cost: Number(formState.unit_cost_etb),
                  status: formState.status,
                }
              : b
          )
        );
        setFeedback({ type: 'success', text: `Batch ${editingBatch.batch_number} updated (${formState.status}).` });
      } else {
        await batchesApi.create(formState);
        const refreshed = await batchesApi.list(
          selectedFacility,
          undefined,
          selectedStatus === 'All' ? undefined : selectedStatus
        );
        setBatches(refreshed);
        setFeedback({ type: 'success', text: `Batch lot ${formState.batch_number} registered successfully.` });
      }
      setIsModalOpen(false);
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Batch operation failed.' });
    } finally {
      setIsSaving(false);
    }
  };

  const filteredBatches = batches.filter((b) => {
    const q = searchQuery.toLowerCase();
    const batchMatch = b.batch_number.toLowerCase().includes(q);
    const medMatch = b.medicine_name?.toLowerCase().includes(q) || false;
    return batchMatch || medMatch;
  });

  const getExpiryBadge = (days?: number) => {
    if (days === undefined) return null;
    if (days <= 30) {
      return <Badge variant="danger">{days}d Critical Expiry</Badge>;
    }
    if (days <= 90) {
      return <Badge variant="warning">{days}d Warning (&lt;90d)</Badge>;
    }
    return <Badge variant="success">{days}d Shelf Life</Badge>;
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Pharmaceutical Batch &amp; Lot Tracking
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Traceability of lot numbers, manufacturing and expiration dates under FEFO (First-Expired, First-Out).
          </p>
        </div>
        {canMutateBatches && (
          <Button variant="primary" size="sm" onClick={openCreateModal}>
            <Plus className="w-3.5 h-3.5 mr-1.5" />
            Log Batch Lot
          </Button>
        )}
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

      {/* Filter and Search Bar */}
      <div className="grid grid-cols-1 md:grid-cols-3 gap-3 bg-white p-4 rounded-xl border border-slate-200/80 shadow-xs">
        <div className="relative">
          <Search className="w-4 h-4 text-slate-400 absolute left-3 top-2.5" />
          <input
            type="text"
            placeholder="Search lot number or medicine..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        <div>
          <select
            value={selectedFacility || ''}
            onChange={(e) => setSelectedFacility(e.target.value ? Number(e.target.value) : undefined)}
            className="w-full px-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 text-slate-800"
          >
            <option value="">All Facilities</option>
            {facilities.map((f) => (
              <option key={f.id} value={f.id}>
                {f.name}
              </option>
            ))}
          </select>
        </div>

        <div>
          <select
            value={selectedStatus}
            onChange={(e) => setSelectedStatus(e.target.value)}
            className="w-full px-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 text-slate-800"
          >
            <option value="All">All Lot Statuses</option>
            <option value="Active">Active</option>
            <option value="Quarantined">Quarantined</option>
            <option value="Expired">Expired</option>
          </select>
        </div>
      </div>

      {/* Batches Table */}
      <div className="bg-white rounded-xl border border-slate-200/80 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-700">
            <thead className="bg-slate-50/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider border-b border-slate-200/80">
              <tr>
                <th className="px-6 py-3.5">Batch / Lot Number</th>
                <th className="px-6 py-3.5">Medicine</th>
                <th className="px-6 py-3.5">Facility</th>
                <th className="px-6 py-3.5">Expiry Date</th>
                <th className="px-6 py-3.5">Remaining Stock</th>
                <th className="px-6 py-3.5">Unit Cost (ETB)</th>
                <th className="px-6 py-3.5">Shelf Life Status</th>
                <th className="px-6 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredBatches.map((b) => (
                <tr key={b.id} className="hover:bg-slate-50/60 transition-colors">
                  <td className="px-6 py-3.5 font-mono font-semibold text-slate-900">
                    {b.batch_number}
                  </td>
                  <td className="px-6 py-3.5 font-medium text-slate-800">
                    {b.medicine_name}
                  </td>
                  <td className="px-6 py-3.5 text-slate-600">
                    {b.facility_name || 'Tikur Anbessa Hospital'}
                  </td>
                  <td className="px-6 py-3.5 font-mono text-slate-700">
                    {b.expiry_date}
                  </td>
                  <td className="px-6 py-3.5 font-semibold text-slate-900">
                    {(b.current_quantity ?? 0).toLocaleString()} units
                  </td>
                  <td className="px-6 py-3.5 font-medium text-slate-800">
                    {(b.unit_cost ?? 0).toFixed(2)} ETB
                  </td>
                  <td className="px-6 py-3.5">
                    <div className="flex flex-col gap-1 items-start">
                      {getExpiryBadge(b.days_to_expiry)}
                      {b.status !== 'Active' && (
                        <Badge variant={b.status === 'Quarantined' ? 'warning' : 'danger'}>{b.status}</Badge>
                      )}
                    </div>
                  </td>
                  <td className="px-6 py-3.5 text-right">
                    {canMutateBatches ? (
                      <Button variant="outline" size="sm" onClick={() => openEditModal(b)}>
                        <Pencil className="w-3 h-3 mr-1" />
                        Update
                      </Button>
                    ) : (
                      <span className="text-[11px] text-slate-400">Read-Only</span>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        {!isLoading && filteredBatches.length === 0 && (
          <EmptyState
            title="No Batches Found"
            description="No lots match the current filter criteria."
          />
        )}
      </div>

      <Modal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title={editingBatch ? `Update Batch ${editingBatch.batch_number}` : 'Register Pharmaceutical Batch Lot'}
        subtitle="Batch quantities and quarantine statuses are synchronized with FEFO expiry alerts."
      >
        <form onSubmit={handleSaveBatch} className="space-y-3 text-xs">
          {!editingBatch && (
            <div className="grid grid-cols-2 gap-3">
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Facility</label>
                <select
                  value={formState.facility_id}
                  onChange={(e) => setFormState({ ...formState, facility_id: Number(e.target.value) })}
                  className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
                >
                  {facilities.map((f) => (
                    <option key={f.id} value={f.id}>
                      {f.name}
                    </option>
                  ))}
                </select>
              </div>
              <div>
                <label className="block font-semibold text-slate-700 mb-1">Medicine</label>
                <select
                  value={formState.medicine_id}
                  onChange={(e) => setFormState({ ...formState, medicine_id: Number(e.target.value) })}
                  className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
                >
                  {medicines.map((m) => (
                    <option key={m.id} value={m.id}>
                      {m.name}
                    </option>
                  ))}
                </select>
              </div>
            </div>
          )}
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Batch Number</label>
              <input
                type="text"
                required
                disabled={Boolean(editingBatch)}
                value={formState.batch_number}
                onChange={(e) => setFormState({ ...formState, batch_number: e.target.value })}
                placeholder="BATCH-ETH-2026X"
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg disabled:bg-slate-100"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Status</label>
              <select
                value={formState.status}
                onChange={(e) => setFormState({ ...formState, status: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              >
                <option value="Active">Active</option>
                <option value="Quarantined">Quarantined</option>
                <option value="Expired">Expired</option>
                <option value="Depleted">Depleted</option>
              </select>
            </div>
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Expiry Date</label>
              <input
                type="date"
                required
                disabled={Boolean(editingBatch)}
                value={formState.expiry_date}
                onChange={(e) => setFormState({ ...formState, expiry_date: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg disabled:bg-slate-100"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Remaining Qty</label>
              <input
                type="number"
                min={0}
                value={formState.quantity_remaining}
                onChange={(e) => setFormState({ ...formState, quantity_remaining: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Unit Cost (ETB)</label>
              <input
                type="number"
                step="0.01"
                min={0}
                value={formState.unit_cost_etb}
                onChange={(e) => setFormState({ ...formState, unit_cost_etb: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
            <Button type="button" variant="outline" size="sm" onClick={() => setIsModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" isLoading={isSaving}>
              {editingBatch ? 'Save Batch' : 'Register Batch'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
