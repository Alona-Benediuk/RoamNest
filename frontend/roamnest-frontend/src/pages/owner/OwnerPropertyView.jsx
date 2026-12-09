import { useEffect, useMemo, useRef, useState } from 'react';
import { Link, useNavigate, useParams } from 'react-router-dom';
import { MapContainer, TileLayer, CircleMarker } from 'react-leaflet';
import { getAmenities, updateProperty } from '../../api/properties';
import { getPropertyReviews } from '../../api/reviews';
import { getOwnerBookings } from '../../api/owner';
import { updateRoom, savePolicy, uploadPropertyImage, getOwnerPropertyById } from '../../api/ownerProperty';
import { useAuth } from '../../hooks/useAuth';
import Icon from '../../components/common/Icon';
import LogoMark from '../../components/common/LogoMark';
import OwnerMonthCalendar from '../../components/cabinet/OwnerMonthCalendar';
import { asList } from '../../components/cabinet/useCabinetData';
import placeholder from '../../assets/property-placeholder.jpg';
import './OwnerPropertyView.css';

const DEFAULT_POLICY = {
    check_in_time: '15:00:00',
    check_out_time: '10:00:00',
    minimum_age: 18,
    children_allowed: true,
    children_min_age: 3,
    children_max_age: 17,
    pets_allowed: false,
    smoking_allowed: false,
};

// іконка зручності за назвою
const AMENITY_ICON = [
    [/пляж|beach/i, 'beach'], [/балкон|терас/i, 'balcony'], [/pet|тварин/i, 'paw'],
    [/прал|washing/i, 'washer'], [/мікрохв|microwave/i, 'microwave'], [/ванн|bath/i, 'tub'],
    [/барбек|bbq|гриль/i, 'grill'], [/парков|parking/i, 'car'], [/wi-?fi|інтернет/i, 'search'],
];
const amenityIcon = (name) => AMENITY_ICON.find(([re]) => re.test(name))?.[1] || 'home';

const persons = (n) => {
    const m10 = n % 10, m100 = n % 100;
    if (m10 === 1 && m100 !== 11) return `${n} особа`;
    if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return `${n} особи`;
    return `${n} осіб`;
};
const hhmm = (t) => (t || '').slice(0, 5);
const ddmm = (s) => (s ? s.split('-').reverse().slice(0, 2).join('.') : '');
const avg = (list, key) => (list.length ? (list.reduce((s, r) => s + (Number(r[key]) || 0), 0) / list.length) : 0);
const fmt = (n) => (Math.round(n * 10) / 10).toString();
const scoreWord = (n) => (n >= 9 ? 'Відмінно' : n >= 8 ? 'Дуже добре' : n >= 6 ? 'Добре' : 'Задовільно');
const MONTHS_GEN = ['січень', 'лютий', 'березень', 'квітень', 'травень', 'червень', 'липень', 'серпень', 'вересень', 'жовтень', 'листопад', 'грудень'];

// з об'єкта API — тільки те, що можна редагувати на цій сторінці
const toDraft = (p) => {
    const room = p.rental_units?.[0] || {};
    return {
        title: p.title || '',
        description: p.description || '',
        additional_information: p.additional_information || '',
        country: p.country || '',
        city: p.city || '',
        address: p.address || '',
        amenities: (p.amenities || []).map((a) => a.id),
        room: {
            price_per_night: room.price_per_night ?? '',
            max_guests: room.max_guests ?? 1,
            bedrooms: room.bedrooms ?? 1,
            bathrooms: room.bathrooms ?? 1,
        },
        policy: { ...DEFAULT_POLICY, ...(p.policy || {}) },
    };
};

const EditLink = ({ section, editing, toggle }) => (
    <button type="button" className="rn-pv-edit" onClick={() => toggle(section)}>
        {editing[section] ? 'Готово' : 'Редагування'} <Icon name="pencil" size="1em" />
    </button>
);

const OwnerPropertyView = () => {
    const { id } = useParams();
    const { user } = useAuth();
    const navigate = useNavigate();
    const fileRef = useRef(null);

    const [property, setProperty] = useState(null);
    const [draft, setDraft] = useState(null);
    const [allAmenities, setAllAmenities] = useState([]);
    const [reviews, setReviews] = useState([]);
    const [bookings, setBookings] = useState([]);
    const [editing, setEditing] = useState({});
    const [photo, setPhoto] = useState(0);
    const [saving, setSaving] = useState(false);
    const [message, setMessage] = useState('');
    const [reload, setReload] = useState(0);

    useEffect(() => {
        const load = async () => {
            try {
                const p = await getOwnerPropertyById(id, user?.id);
                setProperty(p);
                setDraft(toDraft(p));
            } catch (err) {
                if (err.response?.status === 404) navigate('/owner/dashboard');
            }
            getAmenities().then((d) => setAllAmenities(asList(d))).catch(() => {});
            getPropertyReviews(id).then((d) => setReviews(asList(d))).catch(() => {});
            if (user) {
                getOwnerBookings(user.id)
                    .then((d) => setBookings(asList(d).filter((b) => String(b.property_id) === String(id))))
                    .catch(() => {});
            }
        };
        load();
    }, [id, user, navigate, reload]);

    const original = useMemo(() => (property ? toDraft(property) : null), [property]);
    const dirty = draft && original && JSON.stringify(draft) !== JSON.stringify(original);

    if (!property || !draft) return <div className="loader">Завантаження...</div>;

    const room = property.rental_units?.[0];
    const images = property.images || [];
    const gallery = images.length ? images.map((i) => i.image_url) : [placeholder];
    const amenityById = Object.fromEntries([...allAmenities, ...(property.amenities || [])].map((a) => [a.id, a]));
    const shownAmenities = draft.amenities.map((aid) => amenityById[aid]).filter(Boolean);
    const hasParking = shownAmenities.some((a) => /парков|parking/i.test(a.name));
    const lat = Number(property.latitude), lng = Number(property.longitude);
    const hasCoords = Number.isFinite(lat) && Number.isFinite(lng) && property.latitude != null;
    const bookingById = Object.fromEntries(bookings.map((b) => [b.id, b]));
    const upcoming = bookings
        .filter((b) => b.status !== 'CANCELLED' && b.check_out >= new Date().toISOString().slice(0, 10))
        .sort((a, b) => a.check_in.localeCompare(b.check_in));

    /* ---------- зміни ---------- */
    const toggle = (section) => setEditing((e) => ({ ...e, [section]: !e[section] }));
    const set = (key, value) => setDraft((d) => ({ ...d, [key]: value }));
    const setRoom = (key, value) => setDraft((d) => ({ ...d, room: { ...d.room, [key]: value } }));
    const setPolicy = (key, value) => setDraft((d) => ({ ...d, policy: { ...d.policy, [key]: value } }));
    const toggleAmenity = (aid) => set('amenities', draft.amenities.includes(aid)
        ? draft.amenities.filter((x) => x !== aid) : [...draft.amenities, aid]);

    const handleSave = async () => {
        setSaving(true);
        setMessage('');
        try {
            const propFields = ['title', 'description', 'additional_information', 'country', 'city', 'address'];
            const propPatch = {};
            propFields.forEach((f) => { if (draft[f] !== original[f]) propPatch[f] = draft[f]; });
            if (JSON.stringify(draft.amenities) !== JSON.stringify(original.amenities)) propPatch.amenities = draft.amenities;
            if (Object.keys(propPatch).length) await updateProperty(id, propPatch);

            if (room && JSON.stringify(draft.room) !== JSON.stringify(original.room)) {
                await updateRoom(room.id, {
                    price_per_night: Number(draft.room.price_per_night),
                    max_guests: Number(draft.room.max_guests),
                    bedrooms: Number(draft.room.bedrooms),
                    bathrooms: Number(draft.room.bathrooms),
                });
            }

            if (JSON.stringify(draft.policy) !== JSON.stringify(original.policy)) {
                // лише поля правил (без інструкцій виїзду)
                const policy = Object.fromEntries(Object.keys(DEFAULT_POLICY).map((k) => [k, draft.policy[k]]));
                await savePolicy(id, policy, !!property.policy);
            }

            setEditing({});
            setMessage('Зміни збережено');
            setReload((r) => r + 1);
        } catch (err) {
            const d = err.response?.data;
            setMessage(d ? `Помилка: ${Object.values(d).flat().join(' ')}` : 'Не вдалося зберегти.');
        } finally {
            setSaving(false);
        }
    };

    const handleUpload = async (e) => {
        const files = Array.from(e.target.files || []);
        e.target.value = '';
        if (!files.length) return;
        setMessage('Завантаження фото…');
        try {
            for (const [i, file] of files.entries()) {
                await uploadPropertyImage(id, file, !images.length && i === 0);
            }
            setMessage('Фото додано');
            setReload((r) => r + 1);
        } catch (err) {
            setMessage(err.response?.data?.detail || 'Не вдалося завантажити фото.');
        }
    };

    const avgOverall = avg(reviews, 'overall_rating');
    const reviewPhotos = reviews.flatMap((r) => (r.images || []).map((i) => i.image_url)).filter(Boolean);
    const stripPhotos = (reviewPhotos.length ? reviewPhotos : images.map((i) => i.image_url)).slice(0, 8);

    return (
        <div className="rn-pv">
            {/* ---------- Фото ---------- */}
            <section className="rn-pv-hero" style={{ backgroundImage: `url(${gallery[photo % gallery.length]})` }}>
                <div className="rn-pv-hero__top">
                    <button type="button" className="rn-pv-back" onClick={() => navigate(-1)}>
                        <span aria-hidden="true">↰</span> Назад
                    </button>
                    <nav className="rn-pv-crumbs">
                        <Link to="/">Головна</Link>\<Link to="/owner/dashboard">Кабінет</Link>\<span>{property.title}</span>
                    </nav>
                </div>

                {!images.length && <p className="rn-pv-hero__empty">Фото ще не додано — так виглядатиме обкладинка</p>}

                {gallery.length > 1 && (
                    <>
                        <button type="button" className="rn-pv-hero__arrow is-left" onClick={() => setPhoto((p) => (p - 1 + gallery.length) % gallery.length)} aria-label="Попереднє фото">‹</button>
                        <button type="button" className="rn-pv-hero__arrow is-right" onClick={() => setPhoto((p) => (p + 1) % gallery.length)} aria-label="Наступне фото">›</button>
                    </>
                )}

                <div className="rn-pv-hero__dots">
                    {gallery.map((src, i) => (
                        <button key={src} type="button" className={i === photo % gallery.length ? 'is-active' : ''} onClick={() => setPhoto(i)} aria-label={`Фото ${i + 1}`} />
                    ))}
                </div>

                <button type="button" className="rn-pv-hero__add" onClick={() => fileRef.current?.click()}>+ Додати фото</button>
                <input ref={fileRef} type="file" accept="image/*" multiple hidden onChange={handleUpload} />
            </section>

            <div className="rn-pv__layout">
                {/* ================= Ліва колонка ================= */}
                <div className="rn-pv__main">
                    <div className="rn-pv-block">
                        <EditLink section="title" editing={editing} toggle={toggle} />
                        {editing.title
                            ? <input className="rn-pv-input rn-pv-input--title" value={draft.title} onChange={(e) => set('title', e.target.value)} />
                            : <h1 className="rn-pv-title">{draft.title}</h1>}
                    </div>

                    <div className="rn-pv-row">
                        {/* Дім */}
                        <div className="rn-pv-block">
                            <h2 className="rn-pv-h2">Дім <EditLink section="home" editing={editing} toggle={toggle} /></h2>
                            <div className="rn-pv-home">
                                {[
                                    ['bath', 'Ванна кімната', 'bathrooms'],
                                    ['bed', 'Спальня', 'bedrooms'],
                                    ['peopleFill', null, 'max_guests'],
                                ].map(([icon, label, key]) => (
                                    <div className="rn-pv-home__item" key={key}>
                                        <Icon name={icon} size="22" />
                                        {editing.home ? (
                                            <input type="number" min="1" value={draft.room[key]} onChange={(e) => setRoom(key, e.target.value)} aria-label={label || 'Гостей'} />
                                        ) : (
                                            <span>{label ? <>{label}<br />({draft.room[key]})</> : persons(Number(draft.room[key]))}</span>
                                        )}
                                    </div>
                                ))}
                            </div>
                        </div>

                        {/* Адреса */}
                        <div className="rn-pv-block rn-pv-block--grow">
                            <h2 className="rn-pv-h2">Адреса <EditLink section="address" editing={editing} toggle={toggle} /></h2>
                            <div className="rn-pv-address">
                                <div className="rn-pv-address__map">
                                    {hasCoords && (
                                        <MapContainer center={[lat, lng]} zoom={12} zoomControl={false} dragging={false} scrollWheelZoom={false} doubleClickZoom={false} attributionControl={false} style={{ width: '100%', height: '100%' }}>
                                            <TileLayer url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png" />
                                            <CircleMarker center={[lat, lng]} radius={5} pathOptions={{ color: '#102A6B', fillOpacity: 1 }} />
                                        </MapContainer>
                                    )}
                                </div>
                                {editing.address ? (
                                    <div className="rn-pv-address__edit">
                                        <input className="rn-pv-input" placeholder="Країна" value={draft.country} onChange={(e) => set('country', e.target.value)} />
                                        <input className="rn-pv-input" placeholder="Місто" value={draft.city} onChange={(e) => set('city', e.target.value)} />
                                        <input className="rn-pv-input" placeholder="Адреса" value={draft.address} onChange={(e) => set('address', e.target.value)} />
                                    </div>
                                ) : (
                                    <div className="rn-pv-address__text">
                                        {hasCoords && (
                                            <a href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lng}#map=15/${lat}/${lng}`} target="_blank" rel="noreferrer">Відкрити мапу</a>
                                        )}
                                        <p>{[draft.address, draft.city, draft.country].filter(Boolean).join(', ')}</p>
                                        {hasParking && <span className="rn-pv-parking"><Icon name="car" size="14" /> Парковка на території</span>}
                                    </div>
                                )}
                            </div>
                        </div>
                    </div>

                    {/* Зручності */}
                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Зручності <EditLink section="amenities" editing={editing} toggle={toggle} /></h2>
                        <div className="rn-pv-panel rn-pv-amenities">
                            {(editing.amenities ? allAmenities : shownAmenities).map((a) => {
                                const on = draft.amenities.includes(a.id);
                                return editing.amenities ? (
                                    <button type="button" key={a.id} className={`rn-pv-pill ${on ? 'is-on' : 'is-off'}`} onClick={() => toggleAmenity(a.id)} aria-pressed={on}>
                                        <Icon name={amenityIcon(a.name)} size="20" /> {a.name}
                                    </button>
                                ) : (
                                    <span key={a.id} className="rn-pv-pill"><Icon name={amenityIcon(a.name)} size="20" /> {a.name}</span>
                                );
                            })}
                            {!editing.amenities && !shownAmenities.length && <p className="rn-pv-empty">Зручності ще не вказано.</p>}
                        </div>
                    </div>

                    {/* Правила */}
                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Правила проживання <EditLink section="rules" editing={editing} toggle={toggle} /></h2>
                        {editing.rules ? (
                            <div className="rn-pv-rules-edit">
                                <label>Заїзд після <input type="time" value={hhmm(draft.policy.check_in_time)} onChange={(e) => setPolicy('check_in_time', `${e.target.value}:00`)} /></label>
                                <label>Виїзд до <input type="time" value={hhmm(draft.policy.check_out_time)} onChange={(e) => setPolicy('check_out_time', `${e.target.value}:00`)} /></label>
                                <label>Мінімальний вік <input type="number" min="0" value={draft.policy.minimum_age} onChange={(e) => setPolicy('minimum_age', Number(e.target.value))} /></label>
                                <label>Максимум гостей <input type="number" min="1" value={draft.room.max_guests} onChange={(e) => setRoom('max_guests', e.target.value)} /></label>
                                <label><input type="checkbox" checked={draft.policy.children_allowed} onChange={(e) => setPolicy('children_allowed', e.target.checked)} /> Можна з дітьми</label>
                                <label>Вік дітей від <input type="number" min="0" value={draft.policy.children_min_age} onChange={(e) => setPolicy('children_min_age', Number(e.target.value))} /> до <input type="number" min="0" value={draft.policy.children_max_age} onChange={(e) => setPolicy('children_max_age', Number(e.target.value))} /></label>
                                <label><input type="checkbox" checked={draft.policy.pets_allowed} onChange={(e) => setPolicy('pets_allowed', e.target.checked)} /> Можна з тваринами</label>
                                <label><input type="checkbox" checked={draft.policy.smoking_allowed} onChange={(e) => setPolicy('smoking_allowed', e.target.checked)} /> Куріння дозволено</label>
                            </div>
                        ) : (
                            <div className="rn-pv-rules">
                                <div className="rn-pv-rules__col">
                                    <div className="rn-pv-rule"><b>Заїзд:</b> після {hhmm(draft.policy.check_in_time)}<br /><b>Виїзд:</b> до {hhmm(draft.policy.check_out_time)}</div>
                                    <div className="rn-pv-rule"><b>Мінімальний вік для оренди:</b> {draft.policy.minimum_age} років</div>
                                    <div className="rn-pv-rule"><b>Максимальна кількість гостей:</b> {persons(Number(draft.room.max_guests))}</div>
                                    <div className="rn-pv-rule"><b>Проживання з тваринами:</b> {draft.policy.pets_allowed ? 'дозволено' : 'заборонено'}</div>
                                </div>
                                <div className="rn-pv-rules__col">
                                    <div className="rn-pv-rule rn-pv-rule--round">
                                        <b>Проживання з дітьми:</b>{' '}
                                        {draft.policy.children_allowed
                                            ? `дозволено для дітей віком від ${draft.policy.children_min_age} до ${draft.policy.children_max_age} років`
                                            : 'заборонено'}
                                    </div>
                                    <div className="rn-pv-rule rn-pv-rule--round rn-pv-rule--tall">
                                        {draft.policy.smoking_allowed
                                            ? <><b>Куріння дозволено.</b> Просимо прибирати за собою недопалки та сміття.</>
                                            : <><b>Куріння заборонено.</b> Куріння всередині приміщення тягне за собою штраф. Усе сміття від куріння має бути прибрано.</>}
                                    </div>
                                </div>
                            </div>
                        )}
                    </div>

                    {/* Додаткова інформація */}
                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Додаткова інформація <EditLink section="extra" editing={editing} toggle={toggle} /></h2>
                        {editing.extra
                            ? <textarea className="rn-pv-textarea" rows={10} value={draft.additional_information} onChange={(e) => set('additional_information', e.target.value)} placeholder="Важлива інформація, додаткові збори, безпека житла…" />
                            : <div className="rn-pv-extra">{draft.additional_information || <span className="rn-pv-empty">Додаткову інформацію ще не вказано.</span>}</div>}
                    </div>

                    {/* Опис */}
                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Опис <EditLink section="description" editing={editing} toggle={toggle} /></h2>
                        {editing.description
                            ? <textarea className="rn-pv-textarea" rows={10} value={draft.description} onChange={(e) => set('description', e.target.value)} />
                            : (
                                <div className="rn-pv-panel rn-pv-desc">
                                    <h3>Про це житло</h3>
                                    <p>{draft.description}</p>
                                </div>
                            )}
                    </div>

                    {/* Відгуки */}
                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Відгуки</h2>
                        {reviews.length ? (
                            <>
                                <div className="rn-pv-reviews-top">
                                    <div className="rn-pv-score">
                                        <span className="rn-pv-score__big"><b>{fmt(avgOverall)}</b>/10</span>
                                        <span className="rn-pv-score__count">Відгуків: {reviews.length}</span>
                                        <div className="rn-pv-score__tiles">
                                            {[['cleanliness', 'Чистота'], ['location', 'Локація'], ['amenities', 'Зручності']].map(([k, l]) => (
                                                <span key={k}><b>{fmt(avg(reviews, k))}</b>{l}</span>
                                            ))}
                                        </div>
                                    </div>
                                    {stripPhotos.length > 0 && (
                                        <div className="rn-pv-strip">{stripPhotos.map((src) => <img key={src} src={src} alt="" />)}</div>
                                    )}
                                </div>

                                <div className="rn-pv-review-track">
                                    {reviews.map((r) => {
                                        const b = bookingById[r.booking];
                                        const nights = b ? Math.round((new Date(b.check_out) - new Date(b.check_in)) / 86400000) : null;
                                        const when = b ? `${MONTHS_GEN[Number(b.check_in.slice(5, 7)) - 1]} ${b.check_in.slice(0, 4)} р.` : '';
                                        return (
                                            <article className="rn-pv-review" key={r.id}>
                                                <span className="rn-pv-review__score">{r.overall_rating}/10</span>
                                                <span className="rn-pv-review__word">{scoreWord(r.overall_rating)}</span>
                                                <p className="rn-pv-review__text">{r.comment || 'Без коментаря'}</p>
                                                <div className="rn-pv-review__who">
                                                    <b>{b?.contact_name || 'Гість'}</b>
                                                    {nights ? <span>Тривалість проживання: {nights} ноч. • {when}</span> : null}
                                                </div>
                                            </article>
                                        );
                                    })}
                                </div>
                            </>
                        ) : <p className="rn-pv-empty">Відгуків поки немає. Вони з’являться після завершених бронювань.</p>}
                    </div>

                    <Link to={`/owner/properties/${id}/edit`} className="rn-pv-refill">
                        Заповнити заново <Icon name="pencil" size="1em" />
                    </Link>

                    {/* Календар */}
                    <div className="rn-pv-block">
                        <h2 className="rn-pv-h2">Календар</h2>
                        <OwnerMonthCalendar
                            properties={[property]}
                            bookings={bookings}
                            aside={upcoming.length ? upcoming.map((b) => (
                                <div className="rn-pv-guest" key={b.id}>
                                    <span className="rn-pv-guest__avatar"><Icon name="user" size="60%" /></span>
                                    <div>
                                        <b>{b.contact_name || 'Гість'}</b>
                                        <span>{ddmm(b.check_in)}–{ddmm(b.check_out)}.{b.check_out.slice(0, 4)}</span>
                                        <button type="button" title="Чат з’явиться пізніше">відкрити чат</button>
                                    </div>
                                </div>
                            )) : <p className="rn-pv-empty">Майбутніх бронювань немає.</p>}
                        />
                    </div>
                </div>

                {/* ================= Права колонка ================= */}
                <aside className="rn-pv__side">
                    <div className="rn-pv-price">
                        <div className="rn-pv-price__box">
                            {editing.price ? (
                                <label className="rn-pv-price__edit">$<input type="number" min="1" value={draft.room.price_per_night} onChange={(e) => setRoom('price_per_night', e.target.value)} autoFocus /></label>
                            ) : (
                                <span className="rn-pv-price__big">${Math.round(Number(draft.room.price_per_night) || 0)}</span>
                            )}
                            <span className="rn-pv-price__sub">${Math.round(Number(draft.room.price_per_night) || 0)} за ніч</span>
                            <span className="rn-pv-price__sub">Усі податки та збори включено</span>
                        </div>
                        <button type="button" className="rn-pv-price__btn" onClick={() => toggle('price')} disabled={!room}>
                            {editing.price ? 'Готово' : 'Змінити ціну'}
                        </button>
                    </div>

                    <div className="rn-pv-cancel">
                        <h3>Скасування бронювання</h3>
                        <div className="rn-pv-cancel__line">
                            <span className="rn-pv-cancel__point"><i />Бронювання</span>
                            <span className="rn-pv-cancel__point"><i />Заїзд</span>
                        </div>
                        <p>Повне повернення коштів, якщо гість скасує бронювання до дня заїзду.</p>
                    </div>

                    <button type="button" className="rn-pv-save" onClick={handleSave} disabled={!dirty || saving}>
                        <LogoMark size={30} color="#FA9B00" /> {saving ? 'Збереження…' : 'Зберегти'}
                    </button>
                    {dirty && !saving && <p className="rn-pv-note">Є незбережені зміни</p>}
                    {message && <p className="rn-pv-note">{message}</p>}
                </aside>
            </div>
        </div>
    );
};

export default OwnerPropertyView;