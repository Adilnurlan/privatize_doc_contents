// Interface text, in one place. Russian for now.

export const t = {
  appName: "Privacy Engine",
  nav: {
    dashboard: "Главная",
    review: "Проверка",
    export: "Экспорт",
    settings: "Настройки",
    soon: "скоро",
  },
  engine: {
    starting: "Движок запускается…",
    ready: "Движок работает",
    stopped: (code: number) => `Движок остановился (код ${code})`,
    unavailable: "Движок недоступен",
    offline: "Офлайн: сеть заблокирована",
    online: "Сетевая защита не подтверждена",
    version: (v: string) => `Версия движка ${v}`,
  },
  dashboard: {
    title: "Главная",
    lead:
      "Документы обрабатываются только на этом компьютере. Автоматическое обнаружение " +
      "никогда не бывает полным: проверяйте результат перед отправкой.",
    formats: "Форматы",
    types: "Категории по умолчанию",
    stoppedHint:
      "Проверьте, что порт 8765 свободен и что в папке проекта выполнен `uv sync`, " +
      "затем перезапустите приложение.",
  },
  upload: {
    title: "Документы",
    drop: "Перетащите файлы сюда",
    dropActive: "Отпустите, чтобы начать анализ",
    or: "или",
    choose: "Выбрать файлы",
    dialogTitle: "Выберите документы",
    filterName: "Документы",
    formats: "PDF, DOCX, XLSX, CSV, TXT",
    waitEngine: "Дождитесь запуска движка.",
    session:
      "Список хранится только до закрытия приложения; документы не сохраняются на диск.",
    empty: "Документов пока нет.",
  },
  document: {
    stage: {
      queued: "В очереди",
      starting: "Начало",
      reading: "Чтение файла",
      loading_models: "Загрузка моделей",
      detecting: "Поиск чувствительных данных",
      exporting: "Экспорт",
      verifying: "Проверка результата",
      writing: "Запись файла",
      done: "Готово",
    },
    found: (n: number) => `Найдено: ${n}`,
    nothingFound:
      "Ничего не найдено. Это не значит, что в документе нет чувствительных данных.",
    pending: (n: number) => `ждут проверки: ${n}`,
    suggestions: (n: number) => `предположения: ${n}`,
    warnings: (n: number) => `Предупреждения: ${n}`,
    blocking: "есть содержимое, которое нельзя проверить",
    review: "Перейти к проверке",
    reviewSoon: "Экран проверки появится на следующем этапе.",
    remove: "Убрать",
    failed: "Не удалось обработать",
  },
  entity: {
    PERSON: "Имена",
    PHONE_NUMBER: "Телефоны",
    EMAIL_ADDRESS: "Эл. почта",
    IP_ADDRESS: "IP-адреса",
    KZ_IIN: "ИИН",
    KZ_BIN: "БИН",
    KZ_IBAN: "IBAN",
    PAYMENT_CARD: "Банковские карты",
    BIC: "БИК",
    DATE_OF_BIRTH: "Даты рождения",
    ADDRESS: "Адреса",
    ORGANIZATION: "Организации",
  } as Record<string, string>,
  errors: {
    path_not_allowed:
      "Движок читает только файлы в домашней папке, кроме скрытых и системных папок.",
    file_not_found: "Файл не найден.",
    not_a_file: "Это не файл (папки не поддерживаются).",
    not_readable: "Нет прав на чтение файла.",
    bad_path: "Недопустимый путь к файлу.",
    unreadable_file: "Файл не удалось прочитать.",
    unreadable_document: "Документ повреждён или его формат не поддерживается.",
    model_missing:
      "Нет нужной модели или она повреждена: выполните `privacy-engine doctor` в папке проекта.",
    too_many_documents: "Слишком много документов в работе: уберите часть из списка.",
    too_many_jobs: "Движок занят: попробуйте чуть позже.",
    job_not_found: "Движок больше не помнит эту задачу.",
    document_not_found: "Движок больше не хранит этот документ: добавьте его снова.",
    engine_unavailable: "Движок недоступен.",
    engine_unreachable: "Движок не отвечает.",
    internal_error: "Внутренняя ошибка движка.",
  } as Record<string, string>,
} as const;

/** A Russian text for an API error code; the engine's own message otherwise. */
export function errorText(code: string, message: string): string {
  return t.errors[code] ?? message;
}

/** A category's Russian name; the type itself for a custom one. */
export function entityName(type: string): string {
  return t.entity[type] ?? type;
}
