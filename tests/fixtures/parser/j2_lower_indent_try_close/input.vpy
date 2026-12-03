module top;
{% for i in range(2): %}
{%     try: %}
wire t{{ i }};
{%     except ValueError: %}
{%         pass %}
{%     # endtry %}
{% endfor %}
wire after;
endmodule
