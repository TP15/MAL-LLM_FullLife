interface HeaderProps {
  iconUrl?: string;
}

const Header = ({ iconUrl }: HeaderProps) => {
  return (
    <header className="w-full py-6 px-4 border-b border-border/30">
      <div className="flex items-center justify-center gap-3">
        {iconUrl ? (
          <img src={iconUrl} alt="MAL-LLM" className="w-10 h-10 rounded-lg" />
        ) : (
          <div className="w-10 h-10 rounded-lg bg-primary/20 flex items-center justify-center pulse-glow">
            <img 
              src="/helmet-2.svg" 
              alt="MAL-LLM" 
              className="w-6 h-6 object-contain" 
            />
          </div>
        )}
        <h1 className="text-2xl font-semibold tracking-tight">
          <span className="text-primary">MAL</span>
          <span className="text-muted-foreground">-LLM</span>
        </h1>
      </div>
    </header>
  );
};

export default Header;