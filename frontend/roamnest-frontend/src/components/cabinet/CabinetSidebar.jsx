import { useState } from 'react';
import logoMark from '../../assets/logo-watermark.png';
import Icon from '../common/Icon';
import { updateProfile } from '../../api/profile';

const GENDER = { FEMALE: 'Жіноча', MALE: 'Чоловіча', OTHER: 'Інше' };
const EMPTY = 'Не вказано';

const formatDate = (value) => {
    if (!value) return EMPTY;
    const [y, m, d] = value.split('-');
    return `${d}.${m}.${y}`;
};

const Info = ({ label, value }) => (
    <div className="rn-cab-info">
        <span className="rn-cab-info__label">{label}</span>
        <span className="rn-cab-info__value">{value || EMPTY}</span>
    </div>
);

const Field = ({ label, children }) => (
    <label className="rn-cab-info rn-cab-info--edit">
        <span className="rn-cab-info__label">{label}</span>
        {children}
    </label>
);

// Ліва колонка кабінету: фото, дані профілю, кнопки
const CabinetSidebar = ({ profile, card, onProfileSaved, onLogout, children }) => {
    const [editing, setEditing] = useState(false);
    const [form, setForm] = useState({});
    const [saving, setSaving] = useState(false);
    const [error, setError] = useState('');

    const startEdit = () => {
        setForm({
            first_name: profile.first_name || '',
            last_name: profile.last_name || '',
            gender: profile.gender || '',
            date_of_birth: profile.date_of_birth || '',
            phone: profile.phone || '',
            address: profile.address || '',
        });
        setError('');
        setEditing(true);
    };

    const change = (e) => setForm({ ...form, [e.target.name]: e.target.value });

    const save = async () => {
        setSaving(true);
        setError('');
        try {
            const data = { ...form, date_of_birth: form.date_of_birth || null };
            const updated = await updateProfile(data);
            onProfileSaved(updated);
            setEditing(false);
        } catch (err) {
            const d = err.response?.data;
            setError(d ? Object.values(d).flat().join(' ') : 'Не вдалося зберегти.');
        } finally {
            setSaving(false);
        }
    };

    return (
        <aside className="rn-cab-side">
            {/* логотип-водяний знак (видно лише на телефоні) */}
            <img className="rn-cab-side__mark" src={logoMark} alt="" aria-hidden="true" />
            <div className="rn-cab-side__avatar">
                {profile.avatar
                    ? <img src={profile.avatar} alt="" />
                    : <Icon name="user" size="58%" />}
            </div>

            {editing ? (
                <div className="rn-cab-side__edit-actions">
                    <button type="button" className="rn-cab-link" onClick={save} disabled={saving}>
                        {saving ? 'Збереження…' : 'Зберегти'}
                    </button>
                    <button type="button" className="rn-cab-link rn-cab-link--muted" onClick={() => setEditing(false)}>
                        Скасувати
                    </button>
                </div>
            ) : (
                <button type="button" className="rn-cab-link" onClick={startEdit}>
                    Редагування <Icon name="pencil" size="1em" />
                </button>
            )}
            {error && <p className="rn-cab-error">{error}</p>}

            <h3 className="rn-cab-side__title">Загальна інформація</h3>
            {editing ? (
                <div className="rn-cab-grid">
                    <Field label="Ім’я"><input name="first_name" value={form.first_name} onChange={change} /></Field>
                    <Field label="Прізвище"><input name="last_name" value={form.last_name} onChange={change} /></Field>
                    <Field label="Стать">
                        <select name="gender" value={form.gender} onChange={change}>
                            <option value="">{EMPTY}</option>
                            {Object.entries(GENDER).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
                        </select>
                    </Field>
                    <Field label="Дата народження"><input type="date" name="date_of_birth" value={form.date_of_birth} onChange={change} /></Field>
                </div>
            ) : (
                <div className="rn-cab-grid">
                    <Info label="Ім’я" value={profile.first_name} />
                    <Info label="Прізвище" value={profile.last_name} />
                    <Info label="Стать" value={GENDER[profile.gender]} />
                    <Info label="Дата народження" value={formatDate(profile.date_of_birth)} />
                </div>
            )}

            <h3 className="rn-cab-side__title">Контакти</h3>
            {editing ? (
                <>
                    <Field label="Телефон"><input name="phone" value={form.phone} onChange={change} /></Field>
                    <Info label="Пошта" value={profile.email} />
                    <Field label="Адреса"><input name="address" value={form.address} onChange={change} /></Field>
                </>
            ) : (
                <>
                    <Info label="Телефон" value={profile.phone} />
                    <Info label="Пошта" value={profile.email} />
                    <Info label="Адреса" value={profile.address} />
                </>
            )}

            <h3 className="rn-cab-side__title">Дані картки</h3>
            {card && <Info label="Номер" value={`**** **** ${card.last4}`} />}
            <button type="button" className="rn-cab-pill-sm" title="Додавання картки з'явиться пізніше">+Додати картку</button>

            <div className="rn-cab-side__buttons">{children}</div>

            <div className="rn-cab-side__bottom">
                <button type="button" className="rn-cab-link" title="Зміна пароля з'явиться пізніше">
                    Змінити пароль <Icon name="pencil" size="1em" />
                </button>
                <button type="button" className="rn-cab-btn rn-cab-btn--danger" onClick={onLogout}>Вихід</button>
            </div>
        </aside>
    );
};

export default CabinetSidebar;