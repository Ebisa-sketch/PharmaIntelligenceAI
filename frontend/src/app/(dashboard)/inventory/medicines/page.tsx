'use client';

import React, { useEffect, useState } from 'react';
import { Card } from '@/components/ui/Card';
import { Badge } from '@/components/ui/Badge';
import { Button } from '@/components/ui/Button';
import { Modal } from '@/components/ui/Modal';
import { EmptyState } from '@/components/ui/EmptyState';
import { medicinesApi } from '@/lib/api';
import { useAuth } from '@/hooks/useAuth';
import { Medicine } from '@/types';
import { Search, Layers, Plus, Pencil, CheckCircle2, AlertTriangle } from 'lucide-react';

export default function MedicinesCatalogPage() {
  const { user } = useAuth();
  const canManageMedicines = ['admin', 'system_admin'].includes(
    (user?.role || '').toLowerCase()
  );
  const [medicines, setMedicines] = useState<Medicine[]>([]);
  const [searchQuery, setSearchQuery] = useState('');
  const [selectedCategory, setSelectedCategory] = useState<string>('All');
  const [selectedVital, setSelectedVital] = useState<string>('All');
  const [isLoading, setIsLoading] = useState(true);
  const [isModalOpen, setIsModalOpen] = useState(false);
  const [editingMedicine, setEditingMedicine] = useState<Medicine | null>(null);
  const [isSaving, setIsSaving] = useState(false);
  const [feedback, setFeedback] = useState<{ type: 'success' | 'error'; text: string } | null>(null);

  const [formState, setFormState] = useState({
    code: '',
    name: '',
    brand_name: '',
    category: 'Anti-infectives / Antibiotics',
    dosage_form: 'Tablet',
    strength: '500mg',
    unit_of_measure: 'Box',
    vital_classification: 'Essential',
    minimum_stock_level: 200,
    reorder_point: 500,
    lead_time_days: 30,
  });

  const openCreateModal = () => {
    setEditingMedicine(null);
    setFormState({
      code: '',
      name: '',
      brand_name: '',
      category: 'Anti-infectives / Antibiotics',
      dosage_form: 'Tablet',
      strength: '500mg',
      unit_of_measure: 'Box',
      vital_classification: 'Essential',
      minimum_stock_level: 200,
      reorder_point: 500,
      lead_time_days: 30,
    });
    setIsModalOpen(true);
  };

  const openEditModal = (med: Medicine) => {
    setEditingMedicine(med);
    setFormState({
      code: med.code,
      name: med.name,
      brand_name: med.brand_name || '',
      category: med.category,
      dosage_form: med.dosage_form,
      strength: med.strength,
      unit_of_measure: med.unit_of_measure,
      vital_classification: med.vital_classification,
      minimum_stock_level: med.minimum_stock_level ?? 200,
      reorder_point: med.reorder_point ?? 500,
      lead_time_days: med.lead_time_days ?? 30,
    });
    setIsModalOpen(true);
  };

  const handleSaveMedicine = async (e: React.FormEvent) => {
    e.preventDefault();
    setIsSaving(true);
    setFeedback(null);
    try {
      if (editingMedicine) {
        const updated = await medicinesApi.update(editingMedicine.id, {
          name: formState.name,
          brand_name: formState.brand_name || undefined,
          category: formState.category,
          vital_classification: formState.vital_classification,
          minimum_stock_level: Number(formState.minimum_stock_level),
          reorder_point: Number(formState.reorder_point),
          lead_time_days: Number(formState.lead_time_days),
        });
        setMedicines((prev) => prev.map((m) => (m.id === editingMedicine.id ? updated : m)));
        setFeedback({ type: 'success', text: `Updated NEML parameters for ${updated.name}.` });
      } else {
        const created = await medicinesApi.create({
          ...formState,
          is_essential: formState.vital_classification !== 'Non-essential',
        });
        setMedicines((prev) => [created, ...prev]);
        setFeedback({ type: 'success', text: `Registered ${created.name} (${created.code}) in NEML catalog.` });
      }
      setIsModalOpen(false);
    } catch (err: any) {
      setFeedback({ type: 'error', text: err.message || 'Failed to save medicine record.' });
    } finally {
      setIsSaving(false);
    }
  };

  useEffect(() => {
    async function loadMedicines() {
      try {
        const data = await medicinesApi.list();
        setMedicines(data);
      } catch (err: any) {
        setFeedback({ type: 'error', text: err?.message || 'Failed to load medicines catalog.' });
      } finally {
        setIsLoading(false);
      }
    }
    loadMedicines();
  }, []);

  const categories = Array.from(new Set(medicines.map((m) => m.category))).filter(Boolean);

  const filteredMedicines = medicines.filter((m) => {
    const q = searchQuery.toLowerCase();
    const nameMatch = m.name.toLowerCase().includes(q) || m.code.toLowerCase().includes(q);
    const categoryMatch = selectedCategory === 'All' || m.category === selectedCategory;
    const vitalMatch = selectedVital === 'All' || m.vital_classification === selectedVital;
    return nameMatch && categoryMatch && vitalMatch;
  });

  const getVitalBadge = (classification: string) => {
    switch (classification) {
      case 'Vital':
        return <Badge variant="danger">Vital (Life-Saving)</Badge>;
      case 'Essential':
        return <Badge variant="warning">Essential</Badge>;
      default:
        return <Badge variant="default">Non-Essential</Badge>;
    }
  };

  return (
    <div className="space-y-6">
      {/* Header */}
      <div className="flex flex-col sm:flex-row sm:items-center sm:justify-between gap-4 border-b border-slate-200/80 pb-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900">
            Ethiopian National Essential Medicines List (NEML)
          </h1>
          <p className="text-xs text-slate-500 mt-1">
            Standardized therapeutic formulary, vital classification, and safety stock parameters.
          </p>
        </div>
        {canManageMedicines && (
          <Button variant="primary" size="sm" onClick={openCreateModal}>
            <Plus className="w-3.5 h-3.5 mr-1.5" />
            Register Medicine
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
            placeholder="Search medicine or code..."
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="w-full pl-9 pr-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500"
          />
        </div>

        <div>
          <select
            value={selectedCategory}
            onChange={(e) => setSelectedCategory(e.target.value)}
            className="w-full px-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 text-slate-800"
          >
            <option value="All">All Therapeutic Categories</option>
            {categories.map((c) => (
              <option key={c} value={c}>
                {c}
              </option>
            ))}
          </select>
        </div>

        <div>
          <select
            value={selectedVital}
            onChange={(e) => setSelectedVital(e.target.value)}
            className="w-full px-3 py-1.5 text-xs bg-slate-50 border border-slate-300 rounded-lg focus:outline-none focus:ring-2 focus:ring-blue-500 text-slate-800"
          >
            <option value="All">All VED Classifications</option>
            <option value="Vital">Vital</option>
            <option value="Essential">Essential</option>
            <option value="Non-essential">Non-Essential</option>
          </select>
        </div>
      </div>

      {/* Medicines Table */}
      <div className="bg-white rounded-xl border border-slate-200/80 shadow-xs overflow-hidden">
        <div className="overflow-x-auto">
          <table className="w-full text-left text-xs text-slate-700">
            <thead className="bg-slate-50/80 text-[11px] font-semibold text-slate-500 uppercase tracking-wider border-b border-slate-200/80">
              <tr>
                <th className="px-6 py-3.5">Code</th>
                <th className="px-6 py-3.5">Generic Name</th>
                <th className="px-6 py-3.5">Category</th>
                <th className="px-6 py-3.5">Dosage / Strength</th>
                <th className="px-6 py-3.5">VED Category</th>
                <th className="px-6 py-3.5">Min Stock Buffer</th>
                <th className="px-6 py-3.5">Lead Time</th>
                <th className="px-6 py-3.5 text-right">Actions</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-100">
              {filteredMedicines.map((m) => (
                <tr key={m.id} className="hover:bg-slate-50/60 transition-colors">
                  <td className="px-6 py-3.5 font-mono text-[11px] font-medium text-slate-500">
                    {m.code}
                  </td>
                  <td className="px-6 py-3.5">
                    <div className="font-semibold text-slate-900">{m.name}</div>
                    {m.brand_name && (
                      <div className="text-[10px] text-slate-400">Brand: {m.brand_name}</div>
                    )}
                  </td>
                  <td className="px-6 py-3.5 text-slate-600">{m.category}</td>
                  <td className="px-6 py-3.5 text-slate-600">
                    {m.dosage_form} ({m.strength})
                  </td>
                  <td className="px-6 py-3.5">{getVitalBadge(m.vital_classification)}</td>
                  <td className="px-6 py-3.5 font-medium text-slate-800">
                    {(m.minimum_stock_level ?? 0).toLocaleString()} {m.unit_of_measure}
                  </td>
                  <td className="px-6 py-3.5 text-slate-600">{m.lead_time_days ?? 0} days</td>
                  <td className="px-6 py-3.5 text-right">
                    {canManageMedicines ? (
                      <Button variant="outline" size="sm" onClick={() => openEditModal(m)}>
                        <Pencil className="w-3 h-3 mr-1" />
                        Edit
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
        {!isLoading && filteredMedicines.length === 0 && (
          <EmptyState
            title="No Medicines Match Filter"
            description="Adjust search or VED filter criteria, or register a new NEML formulation."
          />
        )}
      </div>

      <Modal
        isOpen={isModalOpen}
        onClose={() => setIsModalOpen(false)}
        title={editingMedicine ? `Edit ${editingMedicine.code}` : 'Register Essential Medicine'}
        subtitle="Changes persist directly to the FastAPI PostgreSQL/SQLite NEML formulary."
      >
        <form onSubmit={handleSaveMedicine} className="space-y-3 text-xs">
          <div className="grid grid-cols-2 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">NEML Code</label>
              <input
                type="text"
                required
                disabled={Boolean(editingMedicine)}
                value={formState.code}
                onChange={(e) => setFormState({ ...formState, code: e.target.value })}
                placeholder="MED-AMX-500"
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg disabled:bg-slate-100"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">VED Classification</label>
              <select
                value={formState.vital_classification}
                onChange={(e) => setFormState({ ...formState, vital_classification: e.target.value })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              >
                <option value="Vital">Vital</option>
                <option value="Essential">Essential</option>
                <option value="Non-essential">Non-essential</option>
              </select>
            </div>
          </div>
          <div>
            <label className="block font-semibold text-slate-700 mb-1">Generic Name</label>
            <input
              type="text"
              required
              value={formState.name}
              onChange={(e) => setFormState({ ...formState, name: e.target.value })}
              placeholder="Amoxicillin 500mg Capsule"
              className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
            />
          </div>
          <div className="grid grid-cols-3 gap-3">
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Min Safety Stock</label>
              <input
                type="number"
                min={0}
                value={formState.minimum_stock_level}
                onChange={(e) => setFormState({ ...formState, minimum_stock_level: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Reorder Point</label>
              <input
                type="number"
                min={0}
                value={formState.reorder_point}
                onChange={(e) => setFormState({ ...formState, reorder_point: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
            <div>
              <label className="block font-semibold text-slate-700 mb-1">Lead Time (Days)</label>
              <input
                type="number"
                min={1}
                value={formState.lead_time_days}
                onChange={(e) => setFormState({ ...formState, lead_time_days: Number(e.target.value) })}
                className="w-full px-3 py-1.5 border border-slate-300 rounded-lg"
              />
            </div>
          </div>
          <div className="flex justify-end gap-2 pt-3 border-t border-slate-100">
            <Button type="button" variant="outline" size="sm" onClick={() => setIsModalOpen(false)}>
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" isLoading={isSaving}>
              {editingMedicine ? 'Save Changes' : 'Create Medicine'}
            </Button>
          </div>
        </form>
      </Modal>
    </div>
  );
}
