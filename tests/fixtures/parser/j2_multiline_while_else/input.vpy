module top;
{% i = 0 %}
{% while i < 2: %}
{%     n = 0
    while n < i:
        n += 1
    else: %}
wire e{{ i }};
{%     endwhile %}
wire m{{ i }};
{%     i += 1 %}
{% endwhile %}
endmodule
