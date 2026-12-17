import { useEffect, useMemo, useState } from 'react';
import { useNavigate, useSearchParams } from 'react-router-dom';
import { getAmenities, getProperties } from '../api/properties';
import PropertyListItem from '../components/property/PropertyListItem';
import FiltersSidebar from '../components/property/FiltersSidebar';
import SearchMap from '../components/search/SearchMap';
import Icon from '../components/common/Icon';
import './Search.css';

const PAGE_SIZE = 5;
const STORAGE_KEY = 'roamnest_hero_search';

const TYPE_MAP = {
    'Готелі': ['HOTEL'],
    'Апартаменти': ['APARTMENT', 'ROOM'],
    'Хостели': ['HOSTEL'],
    'Будинки': ['HOUSE', 'VILLA'],
};

const AREA_MAP = {
    'Пляж': 'beach',
    'У центрі міста': 'city',
    'У горах': 'nature',
    'Біля озера': 'nature',
    'У лісі': 'nature',
};

const getTodayISO = () => {
    const d = new Date();
    const tzOffset = d.getTimezoneOffset() * 60000;
    return new Date(d.getTime() - tzOffset).toISOString().split('T')[0];
};

const formatDate = (iso) => {
    if (!iso) return 'Обрати дату';
    const [y, m, d] = iso.split('-');
    return `${d}.${m}.${y}`;
};

const formatGuests = (n) => {
    const num = Number(n);
    if (!num || n === 'any') return 'Будь-яка';
    const mod10 = num % 10;
    const mod100 = num % 100;
    if (mod10 === 1 && mod100 !== 11) return `${num} особа`;
    if (mod10 >= 2 && mod10 <= 4 && (mod100 < 10 || mod100 >= 20)) return `${num} особи`;
    return `${num} осіб`;
};

const encodeGuests = (g) =>
    g === '' || g === null || g === undefined || g === 'any' ? 'any' : String(g);

const decodeGuests = (g) => {
    if (g === null || g === undefined) return '2';
    if (g === '' || g === 'any') return '';
    return String(g);
};

const getPropType = (p) =>
    String(p.property_type || p.type || '').toUpperCase();

const hasAmenity = (property, name) =>
    (property.amenities || []).some(
        (a) => (a.name || '').toLowerCase() === name.toLowerCase()
    );

const applyFilters = (items, f, top) => items.filter((p) => {
    const q = (top.q || '').trim().toLowerCase();
    if (q) {
        const hay = [p.title, p.city, p.country, p.address]
            .filter(Boolean)
            .join(' ')
            .toLowerCase();
        if (!hay.includes(q)) return false;
    }

    const pType = getPropType(p);

    if (top.property_type === 'HOTEL') {
        if (pType && pType !== 'HOTEL') return false;
    } else if (top.property_type === 'HOUSING' || top.property_type === 'LONG_TERM') {
        if (pType === 'HOTEL' || pType === 'HOSTEL') return false;
    } else if (top.property_type && top.property_type !== 'ALL') {
        if (pType && pType !== top.property_type.toUpperCase()) return false;
    }

    const guests = Number(top.guests);
    if (guests > 0) {
        const units = p.rental_units || [];
        if (units.length) {
            if (!units.some((u) => (u.max_guests || 0) >= guests)) return false;
        } else if (p.max_guests != null && Number(p.max_guests) < guests) {
            return false;
        }
    }

    if (f.type?.length) {
        const types = f.type.flatMap((t) => TYPE_MAP[t] || []);
        if (types.length && pType && !types.includes(pType)) return false;
    }

    const wanted = [...(f.amenities || []), ...(f.room || [])];
    if (wanted.length && Array.isArray(p.amenities)) {
        if (wanted.some((name) => !hasAmenity(p, name))) return false;
    }

    if (f.area?.length) {
        const slugs = f.area.map((a) => AREA_MAP[a]).filter(Boolean);
        if (slugs.length && Array.isArray(p.categories)) {
            if (!p.categories.some((c) => slugs.includes(c.slug))) return false;
        }
    }

    const minPrice =
        f.min_price ?? f.priceMin ?? (Array.isArray(f.price) ? f.price[0] : undefined);
    const maxPrice =
        f.max_price ?? f.priceMax ?? (Array.isArray(f.price) ? f.price[1] : undefined);

    if (
        (minPrice !== '' && minPrice !== null && minPrice !== undefined) ||
        (maxPrice !== '' && maxPrice !== null && maxPrice !== undefined)
    ) {
        const units = p.rental_units || [];
        const prices = units.length
            ? units.map((u) => Number(u.price_per_night)).filter((n) => !Number.isNaN(n))
            : p.price_per_night != null
                ? [Number(p.price_per_night)]
                : [];

        if (prices.length) {
            const ok = prices.some((price) => {
                const okMin = minPrice === '' || minPrice == null || price >= Number(minPrice);
                const okMax = maxPrice === '' || maxPrice == null || price <= Number(maxPrice);
                return okMin && okMax;
            });
            if (!ok) return false;
        }
    }

    return true;
});

const SearchField = ({ icon, label, value, children }) => (
    <div className="rn-search-bar__field" style={{ position: 'relative', cursor: 'pointer' }}>
        <span className="rn-search-bar__icon"><Icon name={icon} /></span>
        <span>
            <span className="rn-search-bar__label">{label}</span>
            <span className="rn-search-bar__value">{value}</span>
        </span>
        {children}
    </div>
);

const Search = () => {
    const navigate = useNavigate();
    const [searchParams, setSearchParams] = useSearchParams();
    const today = getTodayISO();

    const [properties, setProperties] = useState([]);
    const [amenitiesList, setAmenitiesList] = useState([]);
    const [loading, setLoading] = useState(true);
    const [filters, setFilters] = useState({});
    const [page, setPage] = useState(0);

    const [topSearch, setTopSearch] = useState(() => ({
        q: searchParams.get('q') || searchParams.get('city') || '',
        check_in: searchParams.get('check_in') || '',
        check_out: searchParams.get('check_out') || '',
        guests: decodeGuests(searchParams.get('guests')),
        property_type: searchParams.get('property_type') || '',
    }));

    // URL -> state (постоянная синхронизация при переходах/изменении query)
    useEffect(() => {
        const urlQ = searchParams.get('q') || searchParams.get('city') || '';
        const urlIn = searchParams.get('check_in') || '';
        const urlOut = searchParams.get('check_out') || '';
        const urlGuests = decodeGuests(searchParams.get('guests'));
        const urlType = searchParams.get('property_type') || '';

        setTopSearch((prev) => {
            if (
                prev.q === urlQ &&
                prev.check_in === urlIn &&
                prev.check_out === urlOut &&
                prev.guests === urlGuests &&
                prev.property_type === urlType
            ) {
                return prev;
            }
            return {
                q: urlQ,
                check_in: urlIn,
                check_out: urlOut,
                guests: urlGuests,
                property_type: urlType,
            };
        });
    }, [searchParams]);

    useEffect(() => {
        getAmenities()
            .then((data) => setAmenitiesList(Array.isArray(data) ? data : data.results || []))
            .catch((err) => console.error('Помилка завантаження зручностей:', err));
    }, []);

    const datesValid =
        topSearch.check_in &&
        topSearch.check_out &&
        topSearch.check_in < topSearch.check_out &&
        topSearch.check_in >= today;

    useEffect(() => {
        let cancelled = false;

        const timer = setTimeout(async () => {
            setLoading(true);

            const params = {};

            if (datesValid) {
                params.check_in = topSearch.check_in;
                params.check_out = topSearch.check_out;
            }

            // Отправляем guests только если выбрано число (не "Будь-яка")
            if (topSearch.guests && topSearch.guests !== 'any') {
                params.guests = topSearch.guests;
            }

            const topType = String(topSearch.property_type || '').toUpperCase();
            if (topType === 'HOTEL') {
                params.property_type = 'HOTEL';
            } else if (['APARTMENT', 'HOUSE', 'HOSTEL', 'ROOM', 'VILLA'].includes(topType)) {
                params.property_type = topType;
            }

            if (filters.type?.length === 1 && !params.property_type) {
                const mapped = TYPE_MAP[filters.type[0]] || [];
                if (mapped.length === 1) {
                    params.property_type = mapped[0];
                }
            }

            if (filters.area?.length === 1) {
                const slug = AREA_MAP[filters.area[0]];
                if (slug) params.category = slug;
            }

            const minPrice = filters.min_price ?? filters.priceMin ?? filters.price?.[0];
            const maxPrice = filters.max_price ?? filters.priceMax ?? filters.price?.[1];

            if (minPrice !== '' && minPrice !== null && minPrice !== undefined) {
                params.min_price = minPrice;
            }
            if (maxPrice !== '' && maxPrice !== null && maxPrice !== undefined) {
                params.max_price = maxPrice;
            }

            const dist = filters.distance_from_center ?? filters.distance;
            if (['1', '3', '5'].includes(String(dist))) {
                params.distance_from_center = dist;
            }

            const sort = filters.ordering ?? filters.sort ?? filters.sortBy ?? filters.sort_by;
            if (sort) {
                const s = String(sort).toLowerCase();
                if (['price', 'price_asc', 'cheapest', 'asc'].includes(s)) {
                    params.ordering = 'price';
                } else if (['-price', 'price_desc', 'expensive', 'desc'].includes(s)) {
                    params.ordering = '-price';
                }
            }

            const amenityNames = [...(filters.amenities || []), ...(filters.room || [])];
            if (amenityNames.length && amenitiesList.length) {
                const ids = amenityNames
                    .map((name) =>
                        amenitiesList.find(
                            (a) => (a.name || '').toLowerCase() === name.toLowerCase()
                        )
                    )
                    .filter(Boolean)
                    .map((a) => a.id);

                if (ids.length) {
                    params.amenities = ids;
                }
            }

            try {
                const data = await getProperties(params);
                if (!cancelled) {
                    const items = Array.isArray(data) ? data : data.results || [];
                    setProperties(items);
                }
            } catch (err) {
                console.error('Помилка пошуку:', err?.response?.data || err);
                if (!cancelled) setProperties([]);
            } finally {
                if (!cancelled) setLoading(false);
            }
        }, 300);

        return () => {
            cancelled = true;
            clearTimeout(timer);
        };
    }, [
        topSearch.check_in,
        topSearch.check_out,
        topSearch.guests,
        topSearch.property_type,
        filters,
        amenitiesList,
        datesValid,
        today,
    ]);

    // state -> URL + localStorage
    useEffect(() => {
        const params = new URLSearchParams();
        if (topSearch.q) params.set('q', topSearch.q);
        if (datesValid) {
            params.set('check_in', topSearch.check_in);
            params.set('check_out', topSearch.check_out);
        }
        // Всегда фиксируем гостей (число или 'any')
        params.set('guests', encodeGuests(topSearch.guests));
        if (topSearch.property_type) {
            params.set('property_type', topSearch.property_type);
        }

        const next = params.toString();
        if (next !== searchParams.toString()) {
            setSearchParams(params, { replace: true });
        }

        try {
            localStorage.setItem(STORAGE_KEY, JSON.stringify(topSearch));
        } catch {}
    }, [topSearch, datesValid, searchParams, setSearchParams]);

    const filtered = useMemo(
        () => applyFilters(properties, filters, topSearch),
        [properties, filters, topSearch]
    );

    const pageCount = Math.max(1, Math.ceil(filtered.length / PAGE_SIZE));
    const visible = filtered.slice(page * PAGE_SIZE, (page + 1) * PAGE_SIZE);

    const handleFiltersChange = (next) => {
        setFilters(next);
        setPage(0);
    };

    const setTopField = (key, value) => {
        setTopSearch((prev) => ({ ...prev, [key]: value }));
        setPage(0);
    };

    const goToPage = (index) => {
        setPage(index);
        window.scrollTo({ top: 0, behavior: 'smooth' });
    };

    const overlayStyle = {
        position: 'absolute',
        inset: 0,
        width: '100%',
        height: '100%',
        opacity: 0,
        cursor: 'pointer',
        zIndex: 5,
    };

    return (
        <div className="rn-search">
            <style>{`
                .rn-date-overlay::-webkit-calendar-picker-indicator {
                    position: absolute;
                    inset: 0;
                    width: 100%;
                    height: 100%;
                    margin: 0;
                    padding: 0;
                    opacity: 0;
                    cursor: pointer;
                }
            `}</style>

            <div className="rn-search__inner">
                <div className="rn-search-bar">
                    <label className="rn-search-bar__input">
                        <span className="rn-search-bar__icon is-dark"><Icon name="search" /></span>
                        <input
                            type="text"
                            placeholder="Країна, місто, адреса..."
                            aria-label="Країна, місто, адреса"
                            value={topSearch.q}
                            onChange={(e) => setTopField('q', e.target.value)}
                        />
                    </label>

                    <SearchField
                        icon="checkIn"
                        label="В'їзд"
                        value={formatDate(topSearch.check_in)}
                    >
                        <input
                            type="date"
                            className="rn-date-overlay"
                            min={today}
                            value={topSearch.check_in}
                            onChange={(e) => {
                                const v = e.target.value;
                                setTopSearch((prev) => ({
                                    ...prev,
                                    check_in: v,
                                    check_out: prev.check_out && v >= prev.check_out ? '' : prev.check_out,
                                }));
                                setPage(0);
                            }}
                            style={overlayStyle}
                        />
                    </SearchField>

                    <SearchField
                        icon="checkOut"
                        label="Виїзд"
                        value={formatDate(topSearch.check_out)}
                    >
                        <input
                            type="date"
                            className="rn-date-overlay"
                            min={topSearch.check_in || today}
                            value={topSearch.check_out}
                            onChange={(e) => setTopField('check_out', e.target.value)}
                            style={overlayStyle}
                        />
                    </SearchField>

                    <SearchField
                        icon="people"
                        label="Кількість"
                        value={formatGuests(topSearch.guests)}
                    >
                        <select
                            value={topSearch.guests}
                            onChange={(e) => setTopField('guests', e.target.value)}
                            aria-label="Кількість осіб"
                            style={overlayStyle}
                        >
                            <option value="">Будь-яка</option>
                            {Array.from({ length: 16 }, (_, i) => i + 1).map((n) => (
                                <option key={n} value={String(n)}>{formatGuests(n)}</option>
                            ))}
                        </select>
                    </SearchField>
                </div>

                <div className="rn-search__toolbar">
                    <button type="button" className="rn-search__back" onClick={() => navigate(-1)}>
                        <span aria-hidden="true">↩</span> Назад
                    </button>
                    {!loading && (
                        <span className="rn-search__count">Знайдено варіантів: {filtered.length}</span>
                    )}
                </div>

                <div className="rn-search__layout">
                    <section className="rn-search__results" aria-label="Результати пошуку">
                        {loading && <div className="loader">Завантаження...</div>}

                        {!loading && visible.map((p) => <PropertyListItem key={p.id} property={p} />)}

                        {!loading && filtered.length === 0 && (
                            <div className="rn-search__empty">
                                <p>За обраними фільтрами нічого не знайдено.</p>
                                <button
                                    type="button"
                                    onClick={() => {
                                        handleFiltersChange({});
                                        setTopSearch({
                                            q: '',
                                            check_in: '',
                                            check_out: '',
                                            guests: '2',
                                            property_type: '',
                                        });
                                    }}
                                >
                                    Скинути фільтри
                                </button>
                            </div>
                        )}

                        {pageCount > 1 && (
                            <nav className="rn-pagination" aria-label="Сторінки">
                                {Array.from({ length: pageCount }, (_, i) => (
                                    <button
                                        key={i}
                                        type="button"
                                        className={i === page ? 'is-active' : ''}
                                        aria-label={`Сторінка ${i + 1}`}
                                        aria-current={i === page ? 'page' : undefined}
                                        onClick={() => goToPage(i)}
                                    />
                                ))}
                            </nav>
                        )}
                    </section>

                    <div className="rn-search__sidebar">
                        <SearchMap properties={filtered} />
                        <FiltersSidebar selected={filters} onChange={handleFiltersChange} />
                    </div>
                </div>
            </div>
        </div>
    );
};

export default Search;