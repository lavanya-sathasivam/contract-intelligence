"use client";

import { useEffect, useRef, useState, type FormEvent } from "react";
import { ApiError } from "@/lib/api/client";
import { createCategory, getCategories, updateCategory } from "@/lib/api/resources";
import type { CategoryRead } from "@/lib/api/types";

function messageFrom(error: unknown): string {
  if (error instanceof ApiError) return error.message;
  if (error instanceof Error) return error.message;
  return "The category request could not be completed.";
}

function formatDate(value: string): string {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return value;
  return new Intl.DateTimeFormat("en-US", { dateStyle: "medium" }).format(date);
}

export function CategoryManagementPage() {
  const [categories, setCategories] = useState<CategoryRead[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const [newName, setNewName] = useState("");
  const [editingId, setEditingId] = useState<number | null>(null);
  const [editName, setEditName] = useState("");
  const [validationError, setValidationError] = useState<string | null>(null);
  const [actionError, setActionError] = useState<string | null>(null);
  const [actionSuccess, setActionSuccess] = useState<string | null>(null);
  const [saving, setSaving] = useState(false);
  const actionInProgressRef = useRef(false);

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    getCategories(controller.signal)
      .then((results) => {
        if (active) setCategories(results);
      })
      .catch((error: unknown) => {
        if (active && !controller.signal.aborted) {
          setLoadError(messageFrom(error));
        }
      })
      .finally(() => {
        if (active) setLoading(false);
      });

    return () => {
      active = false;
      controller.abort();
    };
  }, [reloadKey]);

  function validateName(value: string): string | null {
    if (!value.trim()) return "Enter a category name.";
    if (value.trim().length > 100) {
      return "Category names must be 100 characters or fewer.";
    }
    return null;
  }

  async function submitNewCategory(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (actionInProgressRef.current) return;
    const error = validateName(newName);
    if (error) {
      setValidationError(error);
      return;
    }

    actionInProgressRef.current = true;
    setSaving(true);
    setValidationError(null);
    setActionError(null);
    setActionSuccess(null);
    try {
      const created = await createCategory({ name: newName.trim() });
      setCategories((current) =>
        [...current, created].sort((first, second) =>
          first.name.localeCompare(second.name),
        ),
      );
      setNewName("");
      setActionSuccess(`${created.name} was created.`);
    } catch (requestError: unknown) {
      setActionError(messageFrom(requestError));
    } finally {
      actionInProgressRef.current = false;
      setSaving(false);
    }
  }

  function startEditing(category: CategoryRead) {
    setEditingId(category.id);
    setEditName(category.name);
    setValidationError(null);
    setActionError(null);
    setActionSuccess(null);
  }

  async function submitCategoryUpdate(
    event: FormEvent<HTMLFormElement>,
    categoryId: number,
  ) {
    event.preventDefault();
    if (actionInProgressRef.current) return;
    const error = validateName(editName);
    if (error) {
      setValidationError(error);
      return;
    }

    actionInProgressRef.current = true;
    setSaving(true);
    setValidationError(null);
    setActionError(null);
    setActionSuccess(null);
    try {
      const updated = await updateCategory(categoryId, {
        name: editName.trim(),
      });
      setCategories((current) =>
        current
          .map((category) =>
            category.id === updated.id ? updated : category,
          )
          .sort((first, second) => first.name.localeCompare(second.name)),
      );
      setEditingId(null);
      setActionSuccess(`${updated.name} was updated.`);
    } catch (requestError: unknown) {
      setActionError(messageFrom(requestError));
    } finally {
      actionInProgressRef.current = false;
      setSaving(false);
    }
  }

  return (
    <div className="mx-auto max-w-5xl">
      <header className="mb-7">
        <p className="text-xs font-semibold uppercase tracking-[0.14em] text-slate-500">
          Contract management
        </p>
        <h1 className="mt-2 text-2xl font-semibold tracking-tight text-slate-950 sm:text-3xl">
          Categories
        </h1>
        <p className="mt-2 text-sm leading-6 text-slate-600">
          Maintain the categories available when organizing contracts.
        </p>
      </header>

      <section className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm sm:p-6">
        <h2 className="text-base font-semibold text-slate-950">
          Add a category
        </h2>
        <form
          noValidate
          onSubmit={submitNewCategory}
          className="mt-4 flex flex-col gap-3 sm:flex-row sm:items-end"
        >
          <label className="block flex-1">
            <span className="text-sm font-medium text-slate-800">
              Category name *
            </span>
            <input
              required
              maxLength={100}
              value={newName}
              onChange={(event) => {
                setNewName(event.target.value);
                setValidationError(null);
                setActionError(null);
              }}
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
            />
          </label>
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-slate-900 px-4 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {saving ? "Saving…" : "Create category"}
          </button>
        </form>
        {validationError && (
          <p role="alert" className="mt-3 text-sm text-rose-700">
            {validationError}
          </p>
        )}
        {actionError && (
          <p role="alert" className="mt-3 text-sm text-rose-700">
            Category could not be saved: {actionError}
          </p>
        )}
        {actionSuccess && (
          <p role="status" className="mt-3 text-sm text-emerald-800">
            {actionSuccess}
          </p>
        )}
      </section>

      <section
        aria-labelledby="category-list-heading"
        aria-busy={loading}
        className="mt-6 overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm"
      >
        <div className="border-b border-slate-100 p-5 sm:p-6">
          <h2
            id="category-list-heading"
            className="text-base font-semibold text-slate-950"
          >
            Category list
          </h2>
          <p className="mt-1 text-sm text-slate-500" aria-live="polite">
            {loading
              ? "Loading categories…"
              : `${categories.length} ${categories.length === 1 ? "category" : "categories"}`}
          </p>
        </div>

        {loadError ? (
          <div
            role="alert"
            className="flex flex-col items-start gap-3 p-6 sm:flex-row sm:items-center sm:justify-between"
          >
            <p className="text-sm text-rose-700">
              Categories could not be loaded: {loadError}
            </p>
            <button
              type="button"
              onClick={() => {
                setLoading(true);
                setLoadError(null);
                setReloadKey((key) => key + 1);
              }}
              className="rounded-lg border border-slate-300 px-3.5 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50"
            >
              Try again
            </button>
          </div>
        ) : loading ? (
          <div role="status" className="p-8 text-center text-sm text-slate-600">
            Loading categories…
          </div>
        ) : categories.length === 0 ? (
          <div className="px-6 py-12 text-center">
            <h3 className="text-sm font-semibold text-slate-900">
              No categories yet
            </h3>
            <p className="mt-2 text-sm text-slate-500">
              Create a category to make it available for contract records.
            </p>
          </div>
        ) : (
          <ul className="divide-y divide-slate-100">
            {categories.map((category) => (
              <li key={category.id} className="px-5 py-4 sm:px-6">
                {editingId === category.id ? (
                  <form
                    noValidate
                    onSubmit={(event) =>
                      submitCategoryUpdate(event, category.id)
                    }
                    className="flex flex-col gap-3 sm:flex-row sm:items-end"
                  >
                    <label className="block flex-1">
                      <span className="text-sm font-medium text-slate-800">
                        Category name *
                      </span>
                      <input
                        required
                        maxLength={100}
                        value={editName}
                        onChange={(event) => {
                          setEditName(event.target.value);
                          setValidationError(null);
                          setActionError(null);
                        }}
                        className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2.5 text-sm text-slate-900 outline-none focus:border-slate-500 focus:ring-2 focus:ring-slate-200"
                      />
                    </label>
                    <div className="flex gap-2">
                      <button
                        type="submit"
                        disabled={saving}
                        className="rounded-lg bg-slate-900 px-3.5 py-2.5 text-sm font-semibold text-white hover:bg-slate-700 disabled:opacity-50"
                      >
                        Save
                      </button>
                      <button
                        type="button"
                        disabled={saving}
                        onClick={() => {
                          setEditingId(null);
                          setValidationError(null);
                          setActionError(null);
                        }}
                        className="rounded-lg border border-slate-300 px-3.5 py-2.5 text-sm font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50"
                      >
                        Cancel
                      </button>
                    </div>
                  </form>
                ) : (
                  <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
                    <div className="min-w-0">
                      <p className="truncate text-sm font-semibold text-slate-900">
                        {category.name}
                      </p>
                      <p className="mt-1 text-xs text-slate-500">
                        Category {category.id} · Added{" "}
                        {formatDate(category.created_at)}
                      </p>
                    </div>
                    <button
                      type="button"
                      onClick={() => startEditing(category)}
                      className="self-start text-sm font-semibold text-slate-700 underline decoration-slate-300 underline-offset-4 hover:text-slate-950 sm:self-auto"
                    >
                      Edit category
                    </button>
                  </div>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>
    </div>
  );
}
