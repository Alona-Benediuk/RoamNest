import { useEffect, useMemo, useRef, useState } from 'react';
import { useNavigate, useParams } from 'react-router-dom';
import { MapContainer, TileLayer, CircleMarker, useMap, useMapEvents } from 'react-leaflet';
import { getAmenities, createProperty, updateProperty } from '../../api/properties';
import { useAuth } from '../../hooks/useAuth';
import { createRoom, updateRoom, savePolicy, uploadPropertyImage, getCategories, getOwnerPropertyById } from '../../api/ownerProperty';
import { asList } from '../../components/cabinet/useCabinetData';
import Icon from '../../components/common/Icon';
import './OwnerPropertyForm.css';

const TYPES = [
    ['APARTMENT', 'Квартира'], ['HOUSE', 'Будинок'], ['ROOM', 'Кімната'],
    ['VILLA', 'Вілла'], ['HOTEL', 'Готель'], ['HOSTEL', 'Хостел'],
];
const MULTI_ROOM = ['HOTEL', 'HOSTEL']; // у готелі та хостелі — кілька номерів

// **текст** у зірочках буде жирним
const CANCELLATION = [
    ['FLEXIBLE', 'Гнучка', 'Гість може скасувати бронювання безкоштовно за **24 години** до часу заїзду та отримати 100% повернення коштів. Якщо скасування відбувається пізніше — ви отримуєте оплату за першу ніч проживання.'],
    ['STRICT', 'Сувора', 'Повне повернення коштів діє лише при скасуванні **за 14 днів** до дати заїзду. Якщо гість скасовує бронювання пізніше цього терміну — кошти не повертаються, і ви отримуєте повну виплату.'],
    ['MODERATE', 'Помірна', 'Повне повернення коштів можливе при скасуванні не пізніше ніж **за 5 днів** до заїзду. Якщо гість скасовує поїздку менш ніж за 5 днів — ви отримуєте **50%** від вартості всіх заброньованих ночей.'],
    ['NON_REFUNDABLE', 'Без повернення', 'Гість отримує автоматичну знижку 10% від вашої базової ціни, але погоджується, що при скасуванні поїздки в будь-який момент оплата не повертається.'],
];
const withBold = (text) => text.split('**').map((part, i) => (i % 2 ? <b key={i}>{part}</b> : part));

const AMENITY_ICON = [
    [/пляж|beach/i, 'beach'], [/балкон|терас|balcony/i, 'balcony'], [/pet|тварин/i, 'paw'],
    [/прал|washing/i, 'washer'], [/мікрохв|microwave/i, 'microwave'], [/ванн|bath/i, 'tub'],
    [/барбек|bbq|гриль/i, 'grill'], [/паркін|парков|parking/i, 'car'], [/wi-?fi|інтернет/i, 'wifi'],
    [/кондиц|air/i, 'snowflake'], [/басейн|pool/i, 'pool'], [/кухн|kitchen/i, 'kitchen'],
    [/телев|tv/i, 'tv'], [/праск|iron/i, 'iron'], [/фен|hair/i, 'hairdryer'], [/кав|coffee/i, 'coffee'],
    [/холод|fridge/i, 'fridge'], [/ліфт|elevator/i, 'elevator'], [/камін|fireplace/i, 'fire'],
    [/сад|garden/i, 'garden'], [/трен|спорт|gym/i, 'gym'], [/саун|джакуз|sauna/i, 'sauna'],
    [/дит|baby/i, 'baby'], [/посуд|dishwasher/i, 'dishwasher'], [/душ|shower/i, 'shower'],
];
const amenityIcon = (name) => AMENITY_ICON.find(([re]) => re.test(name))?.[1] || 'home';

// У базі є і англійські, і українські зручності — показуємо лише українські, без повторів
const UA_NAMES = {
    'air conditioning': 'Кондиціонер', kitchen: 'Кухня', parking: 'Паркінг', 'free parking': 'Паркінг',
    'pet friendly': 'Можна з тваринами', 'swimming pool': 'Басейн', pool: 'Басейн', tv: 'Телевізор',
    'washing machine': 'Пральна машина', balcony: 'Балкон', beach: 'Пляж', bbq: 'Барбекю', wifi: 'Wi-Fi', 'wi-fi': 'Wi-Fi',
};
const isUa = (name) => /[а-яіїєґ]/i.test(name);
const cleanAmenities = (list) => {
    const kept = new Map(); // назва → зручність
    const alias = {};       // id дубля → id того, що залишили
    const sorted = [...list].sort((x, y) => Number(isUa(y.name)) - Number(isUa(x.name)));
    sorted.forEach((a) => {
        const name = (isUa(a.name) ? a.name : UA_NAMES[a.name.trim().toLowerCase()] || a.name).trim();
        const key = name.toLowerCase();
        if (kept.has(key)) alias[a.id] = kept.get(key).id;
        else kept.set(key, { id: a.id, name });
    });
    const items = [...kept.values()].sort((x, y) => x.name.localeCompare(y.name, 'uk'));
    return { items, alias };
};

// зрозуміле пояснення помилки від сервера
const humanError = (d) => {
    if (!d) return 'Не вдалося зберегти. Перевірте, чи запущений бекенд.';
    if (typeof d === 'string') return 'Не вдалося зберегти. Спробуйте ще раз.';
    if (d.geocoding) return 'Сервер не зміг перевірити адресу: сервіс карт (photon.komoot.io) зараз недоступний з вашого комп’ютера.';
    if (d.address) return 'Адресу не знайдено. Перевірте країну, місто й адресу.';
    return `Помилка: ${Object.entries(d).map(([k, v]) => `${k} — ${[].concat(v).join(' ')}`).join('; ')}`;
};

const KYIV = [50.4501, 30.5234];
const emptyRoom = (n = 1) => ({
    id: null, title: n > 1 ? `Номер ${n}` : '', description: '',
    max_guests: 2, bedrooms: 1, beds: 1, bathrooms: 1, price_per_night: '', amenities: [], files: [],
});
const DEFAULT_POLICY = {
    check_in_time: '14:00:00', check_out_time: '11:00:00', minimum_age: 18,
    children_allowed: true, children_min_age: 3, children_max_age: 17,
    pets_allowed: false, smoking_allowed: false,
};

/* ---------- дрібні компоненти ---------- */
// бежеве поле: підпис усередині, як у макеті
const Field = ({ label, children, tall, className = '' }) => (
    <label className={`rn-af-field ${tall ? 'rn-af-field--tall' : ''} ${className}`}>
        <span>{label}</span>
        {children}
    </label>
);

const Stepper = ({ label, value, onChange, min = 0 }) => (
    <div className="rn-af-stepper">
        <span>{label}</span>
        <span className="rn-af-stepper__ctrl">
            <button type="button" onClick={() => onChange(Math.max(min, value - 1))} aria-label={`Менше: ${label}`}>◀</button>
            <b>{value}</b>
            <button type="button" onClick={() => onChange(value + 1)} aria-label={`Більше: ${label}`}>▶</button>
        </span>
    </div>
);

const AmenityPicker = ({ all, selected, onChange }) => {
    const [q, setQ] = useState('');
    const list = all.filter((a) => a.name.toLowerCase().includes(q.toLowerCase()));
    const toggle = (id) => onChange(selected.includes(id) ? selected.filter((x) => x !== id) : [...selected, id]);
    return (
        <div className="rn-af-amen">
            <label className="rn-af-amen__search">
                <Icon name="search" size="20" />
                <input placeholder="Пошук" value={q} onChange={(e) => setQ(e.target.value)} />
            </label>
            <div className="rn-af-amen__list">
                {list.map((a) => (
                    <button
                        type="button"
                        key={a.id}
                        className={`rn-af-amen__pill ${selected.includes(a.id) ? 'is-on' : ''}`}
                        onClick={() => toggle(a.id)}
                        aria-pressed={selected.includes(a.id)}
                    >
                        <Icon name={amenityIcon(a.name)} size="18" /> {a.name}
                    </button>
                ))}
                {!list.length && <span className="rn-af-muted">Нічого не знайдено</span>}
            </div>
        </div>
    );
};

const Gallery = ({ existing = [], files, onAdd, onRemove }) => {
    const ref = useRef(null);
    const previews = useMemo(() => files.map((f) => URL.createObjectURL(f)), [files]);
    useEffect(() => () => previews.forEach((u) => URL.revokeObjectURL(u)), [previews]);
    return (
        <div>
            <button type="button" className="rn-af-upload" onClick={() => ref.current?.click()}>
                <span>Завантажити фотографію</span>
                <Icon name="download" size="22" />
            </button>
            <input ref={ref} type="file" accept="image/*" multiple hidden onChange={(e) => { onAdd(Array.from(e.target.files || [])); e.target.value = ''; }} />
            {(existing.length > 0 || previews.length > 0) && (
                <div className="rn-af-thumbs">
                    {existing.map((img) => <img key={img.id} src={img.image_url} alt="" />)}
                    {previews.map((src, i) => (
                        <span key={src} className="rn-af-thumbs__new">
                            <img src={src} alt="" />
                            <button type="button" onClick={() => onRemove(i)} aria-label="Прибрати фото">✕</button>
                        </span>
                    ))}
                </div>
            )}
        </div>
    );
};

// клік по карті ставить мітку
const MapClick = ({ onPick }) => {
    useMapEvents({ click: (e) => onPick([e.latlng.lat, e.latlng.lng]) });
    return null;
};
const Recenter = ({ point }) => {
    const map = useMap();
    useEffect(() => { if (point) map.setView(point, map.getZoom()); }, [point, map]);
    return null;
};

/* ================================================================== */

const OwnerPropertyForm = () => {
    const { id } = useParams();
    const isEdit = Boolean(id);
    const navigate = useNavigate();
    const { user } = useAuth();
    const [published, setPublished] = useState(false); // номер можна опублікувати лише в опублікованому житлі

    const [form, setForm] = useState({
        title: '', property_type: 'APARTMENT', description: '', additional_information: '',
        country: 'Україна', city: '', address: '', amenities: [], categories: [],
        cancellation: 'FLEXIBLE',
    });
    const [point, setPoint] = useState(null); // [lat, lng] або null — тоді бекенд визначить сам
    const [policy, setPolicyState] = useState(DEFAULT_POLICY);
    const [hasPolicy, setHasPolicy] = useState(false);
    const [moreRules, setMoreRules] = useState(false);
    const [rooms, setRooms] = useState([emptyRoom()]);
    const [files, setFiles] = useState([]);
    const [existingImages, setExistingImages] = useState([]);
    const [page, setPage] = useState(0); // 0 — основна анкета, 1..N — номери готелю
    const [typeOpen, setTypeOpen] = useState(false);
    const [allAmenities, setAllAmenities] = useState([]);
    const [amenAlias, setAmenAlias] = useState({});
    const createdId = useRef(null); // якщо обʼєкт уже створено, повторне натискання не створить дубль
    const [longTermCat, setLongTermCat] = useState(null);
    const [loading, setLoading] = useState(isEdit);
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');

    const multi = MULTI_ROOM.includes(form.property_type);
    // «Довгострокова оренда» = категорія з бази (якщо вона є)
    const longTerm = Boolean(longTermCat) && form.categories.includes(longTermCat.id);
    const setLongTerm = (on) => set('categories', on
        ? [...form.categories, longTermCat.id]
        : form.categories.filter((c) => c !== longTermCat.id));

    useEffect(() => {
        getAmenities().then((d) => {
            const { items, alias } = cleanAmenities(asList(d));
            setAllAmenities(items);
            setAmenAlias(alias);
        }).catch(() => {});
        getCategories().then((d) => {
            const cat = asList(d).find((c) => /long|довгостр|month|місяц/i.test(`${c.slug} ${c.name}`));
            setLongTermCat(cat || null);
        }).catch(() => {});
    }, []);

    useEffect(() => {
        if (!isEdit) return;
        getOwnerPropertyById(id, user?.id).then((p) => {
            setPublished(p.status === 'PUBLISHED');
            setForm((f) => ({
                ...f,
                title: p.title || '', property_type: p.property_type || 'APARTMENT',
                description: p.description || '', additional_information: p.additional_information || '',
                country: p.country || '', city: p.city || '', address: p.address || '',
                amenities: (p.amenities || []).map((a) => a.id),
                categories: (p.categories || []).map((c) => c.id),
            }));
            if (p.latitude != null && p.longitude != null) setPoint([Number(p.latitude), Number(p.longitude)]);
            if (p.policy) { setPolicyState({ ...DEFAULT_POLICY, ...p.policy }); setHasPolicy(true); }
            setExistingImages(p.images || []);
            const units = (p.rental_units || []).map((u) => ({
                id: u.id, title: u.title || '', description: u.description || '',
                max_guests: u.max_guests || 1, bedrooms: u.bedrooms || 1, beds: u.beds || 1,
                bathrooms: u.bathrooms || 1, price_per_night: u.price_per_night || '',
                amenities: (u.amenities || []).map((a) => a.id ?? a), files: [],
            }));
            if (units.length) setRooms(units);
        }).catch(() => setError('Не вдалося завантажити об’єкт.')).finally(() => setLoading(false));
    }, [id, isEdit, user?.id]);

    // замінює id англійських дублів на українські
    const norm = (ids) => [...new Set(ids.map((x) => amenAlias[x] ?? x))];
    const set = (key, value) => setForm((f) => ({ ...f, [key]: value }));
    const setPolicy = (key, value) => setPolicyState((p) => ({ ...p, [key]: value }));
    const setRoom = (i, key, value) => setRooms((list) => list.map((r, idx) => (idx === i ? { ...r, [key]: value } : r)));

    // «Додати номер»: перший порожній номер просто відкриваємо, далі — додаємо новий
    const addRoom = () => {
        const first = rooms[0];
        if (page === 0 && rooms.length === 1 && !first.id && !first.title && !first.price_per_night) {
            setPage(1);
            return;
        }
        setRooms((list) => [...list, emptyRoom(list.length + 1)]);
        setPage(rooms.length + 1);
    };

    /* ---------- перевірка і збереження ---------- */
    const validate = () => {
        const missing = [];
        if (!form.title.trim()) missing.push('назву');
        if (!form.description.trim()) missing.push('опис');
        if (!form.country.trim() || !form.city.trim() || !form.address.trim()) missing.push('країну, місто й адресу');
        rooms.forEach((r, i) => {
            if (!(Number(r.price_per_night) > 0)) missing.push(multi ? `ціну номера №${i + 1}` : 'ціну за ніч');
        });
        return missing.length ? `Заповніть: ${missing.join(', ')}.` : '';
    };

    const submit = async () => {
        const problem = validate();
        if (problem) { setError(problem); return; }
        setSaving(true);
        setError('');
        try {
            const categories = form.categories;
            const body = {
                title: form.title.trim(), description: form.description.trim(),
                additional_information: form.additional_information,
                property_type: form.property_type, country: form.country.trim(),
                city: form.city.trim(), address: form.address.trim(),
                amenities: norm(form.amenities), categories,
                ...(point ? { latitude: Number(point[0].toFixed(6)), longitude: Number(point[1].toFixed(6)) } : {}),
            };
            const existingId = isEdit ? id : createdId.current;
            const saved = existingId ? await updateProperty(existingId, body) : await createProperty(body);
            const propertyId = existingId || saved.id;
            createdId.current = propertyId;

            // номери / основне житло
            for (const [i, r] of rooms.entries()) {
                const roomBody = {
                    title: r.title.trim() || (multi ? `Номер ${i + 1}` : form.title.trim()),
                    description: r.description,
                    room_type: multi ? 'ROOM' : form.property_type,
                    price_per_night: Number(r.price_per_night),
                    max_guests: r.max_guests, bedrooms: r.bedrooms, beds: r.beds, bathrooms: r.bathrooms,
                    rooms_count: 1,
                    amenities: norm(multi ? r.amenities : form.amenities),
                    is_published: published,
                };
                const room = r.id ? await updateRoom(r.id, roomBody) : await createRoom(propertyId, roomBody);
                setRoom(i, 'id', room.id); // щоб при повторі не створити номер вдруге
                for (const file of r.files) await uploadPropertyImage(propertyId, file, false, room.id);
                setRoom(i, 'files', []);
            }

            await savePolicy(propertyId, policy, hasPolicy);
            setHasPolicy(true);

            for (const [i, file] of files.entries()) {
                await uploadPropertyImage(propertyId, file, !existingImages.length && i === 0);
            }
            setFiles([]);

            navigate(`/owner/properties/${propertyId}`);
        } catch (err) {
            setError(humanError(err.response?.data));
        } finally {
            setSaving(false);
        }
    };

    if (loading) return <div className="loader">Завантаження...</div>;

    const typeLabel = TYPES.find(([v]) => v === form.property_type)?.[1];
    const roomIndex = page - 1;
    const room = rooms[roomIndex];
    const main = rooms[0];

    const submitBtn = (
        <button type="button" className="rn-af-submit" onClick={submit} disabled={saving}>
            <Icon name="bird" size="26" /> {saving ? 'Збереження…' : isEdit ? 'Зберегти зміни' : 'Надіслати на перевірку'}
        </button>
    );

    return (
        <div className="rn-af">
            <div className="rn-af__top">
                <button type="button" className="rn-af-back" onClick={() => (page ? setPage(page - 1) : navigate(-1))}>
                    <span aria-hidden="true">↰</span> Назад
                </button>
                {page > 0 && <h1 className="rn-af-roomtitle">Об’єкт №{page}</h1>}
            </div>

            {/* =============== Основна анкета =============== */}
            {page === 0 && (
                <div className="rn-af__grid">
                    <section>
                        <h2 className="rn-af-h2">Основна інформація</h2>
                        <div className="rn-af-row">
                            <Field label="Назва об’єкту">
                                <input value={form.title} onChange={(e) => set('title', e.target.value)} />
                            </Field>
                            <div className="rn-af-type">
                                <button type="button" className="rn-af-type__btn" onClick={() => setTypeOpen((v) => !v)} aria-expanded={typeOpen}>
                                    {typeLabel || 'Тип об’єкта'} +
                                </button>
                                {typeOpen && (
                                    <div className="rn-af-type__menu">
                                        {TYPES.map(([v, l]) => (
                                            <button type="button" key={v} className={v === form.property_type ? 'is-on' : ''} onClick={() => { set('property_type', v); setTypeOpen(false); setPage(0); }}>
                                                {l}
                                            </button>
                                        ))}
                                    </div>
                                )}
                            </div>
                        </div>
                        <Field label="Опис" tall>
                            <textarea rows={8} value={form.description} onChange={(e) => set('description', e.target.value)} />
                        </Field>
                    </section>

                    <section>
                        <h2 className="rn-af-h2">Розташування</h2>
                        <Field label="Країна"><input value={form.country} onChange={(e) => set('country', e.target.value)} /></Field>
                        <Field label="Місто"><input value={form.city} onChange={(e) => set('city', e.target.value)} /></Field>
                        <Field label="Адреса"><input value={form.address} onChange={(e) => set('address', e.target.value)} /></Field>
                        <div className="rn-af-map">
                            <span>Додати через карту {!point && <small>(клікніть, щоб поставити мітку; інакше адресу знайде сервер)</small>}</span>
                            <div className="rn-af-map__box">
                                <MapContainer center={point || KYIV} zoom={point ? 13 : 6} scrollWheelZoom={false} style={{ width: '100%', height: '100%' }}>
                                    <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" attribution="© OpenStreetMap" />
                                    <MapClick onPick={setPoint} />
                                    <Recenter point={point} />
                                    {point && <CircleMarker center={point} radius={9} pathOptions={{ color: '#FFF', weight: 3, fillColor: '#2F66D0', fillOpacity: 1 }} />}
                                </MapContainer>
                            </div>
                        </div>
                    </section>

                    {!multi && (
                        <section className="rn-af__wide">
                            <h2 className="rn-af-h2">Місткість та планування</h2>
                            <div className="rn-af-steppers">
                                <Stepper label="Максимальна кількість гостей" value={main.max_guests} min={1} onChange={(v) => setRoom(0, 'max_guests', v)} />
                                <Stepper label="Кількість кімнат" value={main.bedrooms} min={1} onChange={(v) => setRoom(0, 'bedrooms', v)} />
                                <Stepper label="Кількість ліжкових місць" value={main.beds} min={1} onChange={(v) => setRoom(0, 'beds', v)} />
                                <Stepper label="Кількість ванних кімнат" value={main.bathrooms} min={0} onChange={(v) => setRoom(0, 'bathrooms', v)} />
                            </div>
                        </section>
                    )}

                    {!multi && (
                        <section>
                            <h2 className="rn-af-h2">Зручності</h2>
                            <AmenityPicker all={allAmenities} selected={norm(form.amenities)} onChange={(v) => set('amenities', v)} />
                        </section>
                    )}

                    <section className={multi ? 'rn-af__wide' : ''}>
                        <h2 className="rn-af-h2">Додаткова інформація</h2>
                        <Field label="Опис" tall className="rn-af-field--card">
                            <textarea rows={multi ? 5 : 10} value={form.additional_information} onChange={(e) => set('additional_information', e.target.value)} placeholder="Додаткові збори, безпека житла, важлива інформація для гостей…" />
                        </Field>
                    </section>

                    <section>
                        <h2 className="rn-af-h2">Правила дому та безпека</h2>
                        <div className="rn-af-rules">
                            <Field label="Заїзд"><input type="time" value={policy.check_in_time.slice(0, 5)} onChange={(e) => setPolicy('check_in_time', `${e.target.value}:00`)} /></Field>
                            <Field label="Виїзд"><input type="time" value={policy.check_out_time.slice(0, 5)} onChange={(e) => setPolicy('check_out_time', `${e.target.value}:00`)} /></Field>
                            <Field label="Мінімальний вік для оренди"><input type="number" min="0" value={policy.minimum_age} onChange={(e) => setPolicy('minimum_age', Number(e.target.value))} /></Field>
                            <Field label="Проживання з тваринами">
                                <select value={policy.pets_allowed ? 'yes' : 'no'} onChange={(e) => setPolicy('pets_allowed', e.target.value === 'yes')}>
                                    <option value="no">Заборонено</option>
                                    <option value="yes">Дозволено</option>
                                </select>
                            </Field>
                            {moreRules && (
                                <>
                                    <Field label="Проживання з дітьми">
                                        <select value={policy.children_allowed ? 'yes' : 'no'} onChange={(e) => setPolicy('children_allowed', e.target.value === 'yes')}>
                                            <option value="yes">Дозволено</option>
                                            <option value="no">Заборонено</option>
                                        </select>
                                    </Field>
                                    <Field label="Вік дітей (від – до)">
                                        <span className="rn-af-inline">
                                            <input type="number" min="0" value={policy.children_min_age} onChange={(e) => setPolicy('children_min_age', Number(e.target.value))} />–
                                            <input type="number" min="0" value={policy.children_max_age} onChange={(e) => setPolicy('children_max_age', Number(e.target.value))} />
                                        </span>
                                    </Field>
                                    <Field label="Куріння">
                                        <select value={policy.smoking_allowed ? 'yes' : 'no'} onChange={(e) => setPolicy('smoking_allowed', e.target.value === 'yes')}>
                                            <option value="no">Заборонено</option>
                                            <option value="yes">Дозволено</option>
                                        </select>
                                    </Field>
                                </>
                            )}
                        </div>
                        <button type="button" className="rn-af-plus" onClick={() => setMoreRules((v) => !v)} aria-label={moreRules ? 'Менше правил' : 'Більше правил'}>
                            {moreRules ? <span>−</span> : <Icon name="plus" size="20" />}
                        </button>
                    </section>

                    <section>
                        <h2 className="rn-af-h2">Скасування</h2>
                        <div className="rn-af-cancel" role="radiogroup">
                            {CANCELLATION.map(([v, l, text]) => (
                                <label key={v} className="rn-af-cancel__item">
                                    <span className="rn-af-cancel__head">
                                        <input type="radio" name="cancellation" checked={form.cancellation === v} onChange={() => set('cancellation', v)} />
                                        <i /> {l}
                                    </span>
                                    <span className="rn-af-cancel__text"><b>Умови:</b> {withBold(text)}</span>
                                </label>
                            ))}
                        </div>
                        <p className="rn-af-muted">Вибір умов поки не зберігається на сервері — зараз діє повне повернення до дня заїзду.</p>
                    </section>

                    {!multi && (
                        <>
                            <section>
                                <h2 className="rn-af-h2">Галерея</h2>
                                <Gallery existing={existingImages} files={files} onAdd={(f) => setFiles((x) => [...x, ...f])} onRemove={(i) => setFiles((x) => x.filter((_, k) => k !== i))} />
                            </section>
                            <section>
                                <h2 className="rn-af-h2">Ціни</h2>
                                <Field label="Ціна за ніч, $" className="rn-af-field--short">
                                    <input type="number" min="1" value={main.price_per_night} onChange={(e) => setRoom(0, 'price_per_night', e.target.value)} />
                                </Field>
                                <label className="rn-af-check" title={longTermCat ? '' : 'Категорії «Довгострокова оренда» ще немає в базі'}>
                                    <input type="checkbox" checked={longTerm} disabled={!longTermCat} onChange={(e) => setLongTerm(e.target.checked)} />
                                    Довгострокова оренда (від 1 місяця)
                                </label>
                            </section>
                        </>
                    )}

                    {multi && (
                        <section className="rn-af__wide">
                            <h2 className="rn-af-h2">Галерея готелю</h2>
                            <Gallery existing={existingImages} files={files} onAdd={(f) => setFiles((x) => [...x, ...f])} onRemove={(i) => setFiles((x) => x.filter((_, k) => k !== i))} />
                        </section>
                    )}
                </div>
            )}

            {/* =============== Номер готелю =============== */}
            {page > 0 && room && (
                <div className="rn-af__grid">
                    <section>
                        <h2 className="rn-af-h2">Основна інформація</h2>
                        <Field label="Назва номера"><input value={room.title} onChange={(e) => setRoom(roomIndex, 'title', e.target.value)} /></Field>
                        <Field label="Опис" tall>
                            <textarea rows={7} value={room.description} onChange={(e) => setRoom(roomIndex, 'description', e.target.value)} />
                        </Field>
                    </section>
                    <section>
                        <h2 className="rn-af-h2">Місткість та планування</h2>
                        <div className="rn-af-steppers rn-af-steppers--col">
                            <Stepper label="Максимальна кількість гостей" value={room.max_guests} min={1} onChange={(v) => setRoom(roomIndex, 'max_guests', v)} />
                            <Stepper label="Кількість ліжкових місць" value={room.beds} min={1} onChange={(v) => setRoom(roomIndex, 'beds', v)} />
                            <Stepper label="Кількість ванних кімнат" value={room.bathrooms} min={0} onChange={(v) => setRoom(roomIndex, 'bathrooms', v)} />
                            <Stepper label="Кількість кімнат" value={room.bedrooms} min={1} onChange={(v) => setRoom(roomIndex, 'bedrooms', v)} />
                        </div>
                    </section>
                    <section>
                        <h2 className="rn-af-h2">Зручності</h2>
                        <AmenityPicker all={allAmenities} selected={norm(room.amenities)} onChange={(v) => setRoom(roomIndex, 'amenities', v)} />
                    </section>
                    <section>
                        <h2 className="rn-af-h2">Галерея</h2>
                        <Gallery files={room.files} onAdd={(f) => setRoom(roomIndex, 'files', [...room.files, ...f])} onRemove={(i) => setRoom(roomIndex, 'files', room.files.filter((_, k) => k !== i))} />
                        <h2 className="rn-af-h2 rn-af-h2--gap">Ціни</h2>
                        <Field label="Ціна за ніч, $" className="rn-af-field--short">
                            <input type="number" min="1" value={room.price_per_night} onChange={(e) => setRoom(roomIndex, 'price_per_night', e.target.value)} />
                        </Field>
                    </section>
                </div>
            )}

            {/* =============== Кнопки знизу =============== */}
            {error && <p className="rn-af-error">{error}</p>}
            <div className={`rn-af__actions ${multi ? '' : 'rn-af__actions--end'}`}>
                {multi && (
                    <button type="button" className="rn-af-addroom" onClick={addRoom}>
                        Додати номер <Icon name="plus" size="18" />
                    </button>
                )}
                {(!multi || page > 0 || isEdit) && submitBtn}
            </div>

            {multi && rooms.length > 0 && (
                <div className="rn-af-pager" aria-label="Сторінки анкети">
                    <button type="button" className={page === 0 ? 'is-on' : ''} onClick={() => setPage(0)} aria-label="Основна анкета" />
                    {rooms.map((r, i) => (
                        <button type="button" key={r.id || `new-${i}`} className={page === i + 1 ? 'is-on' : ''} onClick={() => setPage(i + 1)} aria-label={`Номер ${i + 1}`} />
                    ))}
                </div>
            )}
        </div>
    );
};

export default OwnerPropertyForm;